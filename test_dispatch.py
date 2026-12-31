import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient,TestServer
from core import Core,WaitForUser
from dispatch import Dispatch
from server import HOST,build
from test_lumo import Model


class ConcurrentOffice(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db=Path(d.name)/'office.sqlite'
        self.model=Model()
        self.model.worker_gate=asyncio.Event()
        self.c=Core(self.db,None,self.model)
        self.client=TestClient(TestServer(build(self.c,parallel_projects=True)))
        self.pool=self.c.pool
        self.pool.available=lambda:True
        self.headers={'Host':HOST,'Origin':'http://'+HOST}
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.enterContext(patch('core.metrics',return_value={'parallel':True}))

    async def command(self,action,**kw):
        response=await self.client.post('/command',headers=self.headers,json=dict(action=action,**kw))
        answer=await response.json()
        self.assertEqual(response.status,200,answer)
        return answer.get("id")

    async def rejected(self,action,**kw):
        response=await self.client.post('/command',headers=self.headers,json=dict(action=action,**kw))
        self.assertEqual(response.status,400,await response.json())

    async def reopen(self,model):
        await self.client.close()
        self.c=Core(self.db,None,model)
        self.client=TestClient(TestServer(build(self.c,parallel_projects=True)))
        self.pool=self.c.pool
        self.pool.available=lambda:True
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def live_snapshot(self):
        async with self.client.ws_connect("/live",headers=self.headers) as ws:
            return await ws.receive_json(timeout=3)

    async def test_latest_crosses_lanes_and_restart_by_completion_time(self):
        hold=asyncio.Event()
        async def local(system,prompt,*args):
            if "Альфа" in prompt:await hold.wait()
            return await self.model(system,prompt,*args)
        self.model.worker_gate.set()
        for lane in self.pool.lanes:lane.model=local
        a=await self.command("consult",task="Напиши заголовок Альфа",roles="Автор",mode="Swarm")
        b=await self.command("consult",task="Напиши заголовок Бета",roles="Автор",mode="Swarm")
        await self.pool.by_id(b).job
        snapshot=await self.live_snapshot()
        self.assertEqual(snapshot["run"]["id"],a)
        self.assertEqual((snapshot["latest"] or {}).get("id"),b)
        self.assertEqual(snapshot["latest"]["artifact"],b+".html")
        self.assertNotIn("agents",snapshot["latest"])
        hold.set()
        await self.pool.by_id(a).job
        await self.reopen(self.model)
        snapshot=await self.live_snapshot()
        self.assertEqual(snapshot["latest"]["id"],a)
        self.assertGreater(next(self.c.lineage(b))["stamp"],next(self.c.lineage(a))["stamp"])
        path=self.c.output/(a+".html")
        original=path.read_bytes()
        path.write_bytes(b"x"*len(original))
        self.assertEqual((await self.live_snapshot())["latest"]["id"],b)
        res=await self.client.get("/result/"+path.name,headers=self.headers)
        self.assertIn(res.status,(404,409))
        self.assertNotIn(b"x"*40,await res.read())
        path.write_bytes(original)
        self.assertEqual((await self.live_snapshot())["latest"]["id"],a)
        path.unlink()
        self.assertEqual((await self.live_snapshot())["latest"]["id"],b)
        (self.c.output/(b+".html")).unlink()
        self.assertIsNone((await self.live_snapshot())["latest"])

    async def test_changed_file_is_not_offered_or_sent(self):
        self.model.worker_gate.set()
        key=await self.command("consult",task="Напиши заголовок Гамма",roles="Автор",mode="Swarm")
        lane=self.pool.by_id(key)
        await lane.job
        path=self.c.output/lane.r["artifact"]
        response=await self.client.get("/result/"+path.name,headers=self.headers)
        self.assertEqual(response.status,200)
        self.assertEqual(await response.read(),path.read_bytes())
        path.write_text("<html><body>Подмена</body></html>")
        response=await self.client.get("/result/"+path.name,headers=self.headers)
        self.assertIn(response.status,(404,409))
        data=await self.live_snapshot()
        self.assertIsNone(data["latest"])
        self.assertFalse(data["run"].get("artifact"))
        self.assertTrue(data["run"]["unavailable"])
        self.assertEqual(next(self.c.lineage(key))["artifact"],path.name)

    async def test_latest_skips_rehash_until_same_size_replacement(self):
        import chief
        self.model.worker_gate.set()
        key=await self.command("consult",task="Напиши заголовок Эхо",roles="Автор",mode="Swarm")
        lane=self.pool.by_id(key)
        await lane.job
        path=self.c.output/lane.r["artifact"]
        with patch("chief.fingerprint",wraps=chief.fingerprint) as fingerprint:
            for _ in range(3):
                self.assertEqual((await self.live_snapshot())["latest"]["id"],key)
            self.assertEqual(fingerprint.call_count,1)
            replacement=path.with_suffix(".temporary")
            replacement.write_bytes(b"_"*path.stat().st_size)
            replacement.replace(path)
            self.assertIsNone((await self.live_snapshot())["latest"])
            self.assertEqual(fingerprint.call_count,2)

    async def test_latest_requires_acceptance_and_complete_receipt(self):
        self.model.worker_gate.set()
        key=await self.command("consult",task="Напиши заголовок Дельта",roles="Автор",mode="Swarm")
        await self.pool.by_id(key).job
        row=next(self.c.lineage(key))
        def persist():
            with self.c.db:
                self.c.db.execute("UPDATE runs SET body=? WHERE id=?",(json.dumps(row),key))
        for state in ("Черновик","На проверке","Нужна доработка"):
            row["state"]=state
            persist()
            self.assertIsNone((await self.live_snapshot())["latest"])
        row["state"]="Готово"
        row["supervision"]["accepted"]=False
        persist()
        self.assertIsNone((await self.live_snapshot())["latest"])
        row["supervision"]["accepted"]=True
        row["supervision"]["files"].append(dict(name=key+".zip",bytes=3,sha256="0"*64))
        persist()
        self.assertIsNone((await self.live_snapshot())["latest"])
        row["supervision"]["files"].pop()
        persist()
        self.assertEqual((await self.live_snapshot())["latest"]["id"],key)

    async def test_opposite_answers_survive_restart_and_parallel_assembly(self):
        release=asyncio.Event()
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system:
                if "Ответ пользователя:" not in prompt:
                    return "ВОПРОС: Добавить эмодзи?"
                await release.wait()
                return "Ответ получен"
            if "Дай только готовый ответ" in system:
                self.assertNotEqual("Альфа" in prompt,"Бета" in prompt)
                name="Альфа" if "Альфа" in prompt else "Бета"
                return name+(" 🌊" if "Добавь эмодзи" in prompt else "")
            return await self.model(system,prompt,shape,*args)
        for lane in self.pool.lanes:lane.model=local
        self.model.worker_gate.set()
        keys=[]
        for label in ("Альфа","Бета"):
            key=await self.command("consult",task="Напиши подпись "+label,roles="Автор",mode="Swarm")
            await self.pool.by_id(key).job
            keys.append(key)
        first,second=keys
        tokens={x["id"]:x["team_questions"][0]["id"] for x in self.c.waiting()}
        await self.reopen(local)
        self.assertIsNone(self.pool.by_id(first))
        await self.rejected("reply_worker",id=first,question=tokens[second],note="Не тот проект")
        for key,note in ((first,"Да"),(second,"Нет")):
            response=await self.command("reply_worker",id=key,question=tokens[key],note=note)
            self.assertEqual(response,key)
            await self.rejected("reply_worker",id=key,question=tokens[key],note="Ещё раз")
        self.assertEqual(len(self.pool.active()),2)
        release.set()
        await asyncio.wait_for(asyncio.gather(*(w.job for w in self.pool.lanes)),4)
        await self.reopen(local)
        rows=[next(self.c.lineage(key)) for key in keys]
        self.assertEqual([r["state"] for r in rows],["Готово","Готово"])
        self.assertEqual([r["result"] for r in rows],["Альфа 🌊","Бета"])
        self.assertEqual([r["respondents"] for r in rows],[["Автор"],["Автор"]])
        self.assertNotEqual(rows[0]["artifact"],rows[1]["artifact"])
        for own,other in (rows,rows[::-1]):
            html=(self.c.output/own["artifact"]).read_text()
            self.assertIn(own["result"],html)
            self.assertNotIn(other["result"].split()[0],html)

    async def test_identical_questions_have_distinct_desk_tokens(self):
        keys=[]
        for _ in range(2):
            key=await self.command("start",task="Сделай",mode="Swarm")
            await self.pool.by_id(key).job
            keys.append(key)
        async def desk(key):
            res=await self.client.get(f"/workstation/{key}/0",params={"role":"Координатор"},headers=self.headers)
            return (await res.json())["question"]["token"]
        first,second=keys
        a,b=await desk(first),await desk(second)
        self.assertNotEqual(a,b)
        await self.reopen(self.model)
        self.assertEqual(await desk(first),a)
        body=dict(id=first,slot="0",role="Координатор",note="Напиши текст про море")
        await self.rejected("reply_desk",question=b,**body)
        await self.rejected("reply",id=first,note="Неясно, на какой вопрос")
        self.assertEqual(len(self.c.waiting()),2)
        self.assertEqual(await self.command("reply_desk",question=a,**body),first)
        await self.rejected("reply_desk",question=a,**body)
        self.assertEqual(await desk(second),b)
        self.model.worker_gate.set()
        await self.pool.by_id(first).job

    async def test_closed_question_cannot_stop_a_different_phase(self):
        key=await self.command("start",task="Напиши письмо.\nЦель: ?\nСпособ: ?",mode="Swarm")
        lane=self.pool.by_id(key)
        await lane.job
        token=self.c.waiting()[0]["question_id"]
        await self.command("reply",id=key,question=token,note="Сообщить об открытии")
        await lane.job
        pending=self.c.waiting()[0]
        await self.rejected("stop",id=key,question=token)
        await self.rejected("reply",id=key,note="Запоздалый ответ")
        self.assertEqual(self.c.waiting(),[pending])
        await self.command("reply",id=key,question=pending["question_id"],note="Письмо")
        await self.rejected("stop",id=key,question=pending["question_id"])
        await self.rejected("pause",id=key,control=key)
        await self.rejected("edit",id=key,control=key,note="Запоздалая правка")
        self.model.worker_gate.set()
        await lane.job
        self.assertEqual(lane.r["state"],"Готово")

    async def test_old_approval_cannot_authorize_a_new_plan_on_same_run(self):
        key=await self.command("consult",task="Напиши текст про горы",roles="Автор",mode="Assistant")
        lane=self.pool.by_id(key)
        await lane.job
        token=self.c.waiting()[0]["question_id"]
        await self.reopen(self.model)
        self.assertEqual(self.c.waiting()[0]["question_id"],token)
        lane=self.pool.by_id(key)
        lane.r["plan"]=["Автор · подготовить другую версию"]
        with self.assertRaises(WaitForUser):
            await lane.confirm()
        current=self.c.waiting()[0]["question_id"]
        self.assertNotEqual(token,current)
        await self.rejected("approve",id=key,question=token)
        self.assertNotIn("approved_plan",lane.r)
        await self.command("stop",id=key,question=current)
        self.assertEqual(lane.r["state"],"Остановлено")

    async def test_confirmation_and_queue_buttons_are_scoped(self):
        key=await self.command("consult",task="Напиши текст про лес",roles="Автор",mode="Assistant")
        lane=self.pool.by_id(key)
        await lane.job
        token=self.c.waiting()[0]["question_id"]
        self.assertTrue(token)
        await self.rejected("approve",id=key,question="old")
        await self.command("approve",id=key,question=token)
        await self.rejected("stop",id=key,question=token)
        other=await self.command("enqueue",task="Напиши текст про реку",mode="Autopilot")
        queued=next(x for x in self.c.waiting() if x["id"]==other)
        self.assertTrue(queued["question_id"])
        await self.rejected("stop",id=other,question=token)
        self.assertEqual(await self.command("stop",id=other,question=queued["question_id"]),other)
        self.assertEqual(next(self.c.lineage(other))["state"],"Остановлено")
        self.model.worker_gate.set()
        await lane.job
        self.assertEqual(lane.r["state"],"Готово")

    async def two(self):
        # Two simultaneous assignments to the same specialist. The saturated
        # two-worker team and a third pending request are tested separately.
        self.enterContext(patch('core.metrics',return_value={'parallel':False}))
        a=await self.command("start",task="Напиши фразу Альфа",mode="Swarm")
        b=await self.command("enqueue",task="Напиши фразу Бета",mode="Swarm")
        async with asyncio.timeout(4):
            while self.model.peak<2 or not all(len(w.r['spans'])>=2 for w in self.pool.active()):
                await asyncio.sleep(.01)
        return self.pool.by_id(a),self.pool.by_id(b)

    async def saturated(self):
        a=await self.command("start",task="Напиши фразу Альфа",mode="Swarm")
        async with asyncio.timeout(4):
            while self.model.active!=2:
                await asyncio.sleep(.01)
        b=await self.command("enqueue",task="Напиши фразу Бета",mode="Swarm")
        async with asyncio.timeout(4):
            while not self.pool.pending_models:
                await asyncio.sleep(.01)
        return a,b,self.pool.by_id(b)

    async def test_wait_for_model_pause_resume(self):
        a,b,lane=await self.saturated()
        async def assignment():
            response=await self.client.get('/capacity',headers=self.headers)
            jobs=[j for p in (await response.json())['people'] for j in p['assignments']]
            self.assertEqual(len([j for j in jobs if j['id']==a]),2)
            return next(j for j in jobs if j['id']==b)
        job=await assignment()
        self.assertTrue(job['waiting_model'])
        self.assertFalse(job['paused'])
        self.assertEqual(job['slot'],0)
        res=await self.client.get(f"/workstation/{b}/0",params={'role':job['role']},headers=self.headers)
        seat=await res.json()
        self.assertTrue(seat['waiting_model'])
        self.assertFalse(seat['active'])
        self.assertEqual(seat['status'],'Ждёт модель')
        island=await (await self.client.get('/island',headers=self.headers)).json()
        self.assertEqual([x['status'] for x in island['links'] if x['id']==b],['Ждёт модель'])
        self.assertEqual(len(island['active']),0 if island['id']==b else 2)
        await self.command('pause',id=b,control=b)
        self.assertFalse(self.pool.pending_models)
        self.assertTrue((await assignment())['paused'])
        await self.command('resume',id=b,control=lane.r['control_id'])
        async with asyncio.timeout(4):
            while not self.pool.pending_models:
                await asyncio.sleep(.01)
        self.assertFalse(lane.r['spans'])
        self.assertFalse(any('Бета' in p for p in self.model.prompts))
        await self.command('stop',id=a,control=a)
        self.model.worker_gate.set()
        await asyncio.wait_for(lane.job,4)
        self.assertEqual(lane.r['state'],'Готово')
        span=lane.r['spans'][0]
        self.assertLess(span['queued_at'],span['start'])
        self.assertEqual(self.model.peak,2)
        self.assertFalse(self.pool.pending_models or self.pool.running_models)

    async def test_stop_without_starting_model(self):
        a,b,lane=await self.saturated()
        await self.command('stop',id=b,control=b)
        self.assertFalse(lane.r['spans'])
        self.assertFalse(self.pool.pending_models)
        self.assertEqual(list(self.pool.running_models.values()),[a,a])
        self.model.worker_gate.set()
        await asyncio.wait_for(self.pool.by_id(a).job,4)
        self.assertFalse(any('Бета' in p for p in self.model.prompts))
        self.assertFalse(self.pool.running_models)

    async def test_saturated_projects_finish_without_intervention(self):
        a,b,lane=await self.saturated()
        first=self.pool.by_id(a)
        self.model.worker_gate.set()
        await asyncio.wait_for(asyncio.gather(first.job,lane.job),5)
        self.assertEqual([first.r['state'],lane.r['state']],['Готово','Готово'])
        self.assertEqual(self.model.peak,2)
        self.assertIn('queued_at',lane.r['spans'][0])
        self.assertFalse(self.pool.pending_models or self.pool.running_models)
        self.assertFalse(any(x.get('waiting_model') for w in (first,lane) for x in w.r['agents']))

    async def test_next_project_priority_and_cancel_at_grant(self):
        order=[]
        async def call(key):
            async with self.pool.inference(key,lambda:None):
                order.append(key)
        async with self.pool.inference('a',lambda:None):
            async with self.pool.inference('a',lambda:None):
                third=asyncio.create_task(call('a'))
                other=asyncio.create_task(call('b'))
                await asyncio.sleep(0)
                self.assertEqual(list(self.pool.pending_models.values()),['a','b'])
            self.assertEqual(list(self.pool.running_models.values()),['a','b'])
            other.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await other
            await asyncio.wait_for(third,1)
        self.assertEqual(order,['a'])
        self.assertFalse(self.pool.pending_models or self.pool.running_models)

    async def test_same_employee_two_seats(self):
        a,b=await self.two()
        async def jobs():
            response=await self.client.get('/capacity',headers=self.headers)
            return {p['role']:p['assignments'] for p in (await response.json())['people'] if p['current']}
        async with asyncio.timeout(3):
            while not any(len(items)==2 for items in (await jobs()).values()):
                await asyncio.sleep(.01)
        role,items=next((k,x) for k,x in (await jobs()).items() if len(x)==2)
        self.assertEqual({x['id'] for x in items},{a.r['id'],b.r['id']})
        for j in items:
            res=await self.client.get(f"/workstation/{j['id']}/{j['slot']}",params={'role':role},headers=self.headers)
            seat=await res.json()
            self.assertEqual(seat['task'],j['project'])
            self.assertIn(j['criterion'],seat['assignment'])
            self.assertTrue(seat['active'])
        first=next(j for j in items if j['id']==a.r['id'])
        args=dict(id=first['id'],role=role,slot=str(first['slot']))
        await self.command('pause',control=first['id'],**args)
        self.assertEqual([(j['id'],j['paused']) for j in (await jobs())[role]],
                         [(b.r['id'],False),(a.r['id'],True)])
        await self.command('stop',control=a.r['control_id'],**args)
        self.assertEqual([j['id'] for j in (await jobs())[role]],[b.r['id']])
        self.assertEqual(b.r['state'],'Работа')
        self.model.worker_gate.set()
        await b.job

    async def test_parallel_stop_resume_and_queue(self):
        a,b=await self.two()
        self.assertIsNot(a,b)
        self.assertEqual(len(self.pool.active()),2)
        self.assertIsNot(a.completed,b.completed)
        self.assertIsNot(a.gate,b.gate)
        self.assertIsNot(a.calls,b.calls)
        c=await self.command("enqueue",task="Напиши фразу Гамма",mode="Swarm")
        self.assertEqual(next(self.c.lineage(c))['state'],'В очереди')
        first,second=a.r['id'],b.r['id']
        await self.command('pause',id=first,control=first)
        self.assertEqual(a.r['state'],'Пауза')
        self.assertEqual(b.r['state'],'Работа')
        res=await self.client.post('/command',headers=self.headers,json=dict(action='stop',id=second,control=first))
        self.assertEqual(res.status,400)
        self.assertEqual(b.r['state'],'Работа')
        await self.command('resume',id=first,control=a.r['control_id'])
        await self.command('stop',id=second,control=second)
        self.model.worker_gate.set()
        await asyncio.wait_for(a.job,4)
        self.c.dispatch()
        await asyncio.wait_for(self.pool.by_id(c).job,4)
        final=[next(self.c.lineage(key)) for key in [first,second,c]]
        self.assertEqual([x['state'] for x in final],['Готово','Остановлено','Готово'])
        self.assertEqual(self.model.peak,2)
        self.assertTrue(all(not ('Альфа' in p and 'Бета' in p) for p in self.model.prompts))
        self.assertFalse(any('Гамма' in p and ('Альфа' in p or 'Бета' in p) for p in self.model.prompts))

    async def test_two_pauses_survive_restart(self):
        a,b=await self.two()
        for lane in (a,b):
            await self.command('pause',id=lane.r['id'],control=lane.r['id'])
        await self.client.close()
        fresh=Core(self.db,None,Model())
        pool=Dispatch(fresh,lambda:True)
        try:
            self.assertEqual({w.r['id'] for w in pool.active()},{w.r['id'] for w in (a,b)})
            for w in pool.lanes:
                self.assertTrue(w.r['paused_restart'])
                await w.control("resume",w.r['id'])
            await asyncio.wait_for(asyncio.gather(*(w.job for w in pool.lanes)),5)
            self.assertEqual([w.r['state'] for w in pool.lanes],['Готово']*2)
        finally:
            await pool.close()
            fresh.close()

    async def test_budget_and_branch(self):
        self.pool.available=lambda:False
        a=await self.command("start",task="Составь короткую фразу",mode="Swarm")
        b=await self.command("enqueue",task="Напиши вторую фразу",mode="Swarm")
        self.assertIsNone(self.pool.by_id(b))
        self.pool.available=lambda:True
        row=next(self.c.lineage(b))
        row['parent']=a
        with self.c.db:
            self.c.db.execute("update runs set body=? where id=?",(json.dumps(row),b))
        self.c.dispatch()
        self.assertIsNone(self.pool.by_id(b))
        await self.command('stop',id=a,control=a)
        self.model.worker_gate.set()
        self.c.dispatch()
        await self.pool.by_id(b).job
        self.assertEqual(next(self.c.lineage(b))['state'],'Готово')

    async def test_stale_answer_cannot_fill_next_decision(self):
        key=await self.command("start",task="Напиши письмо.\nЦель: ?\nСпособ: ?",mode="Swarm")
        lane=self.pool.by_id(key)
        await lane.job
        token=self.c.waiting()[0]['question_id']
        await self.command('reply',id=key,question=token,note='Поздравить команду')
        await lane.job
        pending=self.c.waiting()[0]
        self.assertNotEqual(token,pending['question_id'])
        res=await self.client.post('/command',headers=self.headers,json=dict(
            action='reply',id=key,question=token,note='Повтор'))
        self.assertEqual(res.status,400)
        self.assertEqual(self.c.waiting()[0],pending)
        self.assertEqual(len(lane.r['answers']),1)

    async def test_more_than_three_clarifications(self):
        run=self.c._new_run("Уточни назначение", "Swarm")
        self.c.r=run
        run["answers"]=[(f"Вопрос {i}?",str(i)) for i in range(5)]
        with self.assertRaises(WaitForUser):
            await self.c.ask("Кто принимает решение?")
        self.assertEqual(run["state"],"Вопрос")
        self.assertEqual(run["question"],"Кто принимает решение?")
