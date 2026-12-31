"""Independent office fixtures. No production queue or remote models."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import time

from aiohttp.test_utils import TestClient,TestServer
from core import Core
import chief
from office_rules import classify,manager,FAMILIES
from projects import render,source_project
from server import HOST,build
import studio
from test_lumo import Model
from test_source_site import TEXT


class OfficePolicy(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.model=Model()
        self.systems=[]
        async def local(system,*args):
            self.systems.append(system)
            return await self.model(system,*args)
        self.c=Core(Path(d.name)/'test.sqlite',None,local)
        self.c.output.mkdir(exist_ok=True)
        self.client=TestClient(TestServer(build(self.c,parallel_projects=True)))
        self.headers={'Host':HOST,'Origin':'http://'+HOST}
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.enterContext(patch('core.metrics',return_value={'parallel':True}))

    async def command(self,status=200,**body):
        res=await self.client.post('/command',headers=self.headers,json=body)
        data=await res.json()
        self.assertEqual(res.status,status,data)
        return data

    async def test_real_revision_scope_and_undo(self):
        self.assertEqual(manager(),2)
        self.assertIsNone(classify('Не пиши короче'))
        self.assertIsNone(classify('Сделай короче только сегодня'))
        c=self.c
        c.start('Напиши фразу Альфа','Swarm')
        await c.job
        for note in ['Пиши короче','Сделай короче']:
            c.revise(c.r['id'],note)
            await c.job
        self.assertEqual(c.rules.learned(),[])
        c.start('Напиши фразу Бета','Swarm')
        await c.job
        c.revise(c.r['id'],'Пиши кратко')
        await c.job
        self.assertEqual(len(c.rules.learned()),1)
        self.assertEqual(c.rules.learned()[0]['examples'],2)
        self.assertFalse(c.rules.guidance({'kind':'site'},'Редактор',''))
        self.systems.clear()
        c.start('Напиши фразу Гамма','Swarm')
        await c.job
        self.assertTrue(any(FAMILIES['short'][1] in x for x in self.systems))
        self.assertFalse(any('Альфа' in x for x in self.systems))
        self.assertTrue(c.r.get('applied_rules'))
        choice=dict(action='toggle_rule',family='short',topic='text')
        await self.command(**choice,enabled='0')
        c.rules.observe('text','a'*32,'Пиши короче')
        self.systems.clear()
        c.start('Напиши фразу Дельта','Swarm')
        await c.job
        self.assertFalse(any(FAMILIES['short'][1] in x for x in self.systems))
        await self.command(**choice,enabled='1')
        self.assertTrue(c.rules.learned()[0]['enabled'])

    async def test_one_task_override_preserves_other_preferences(self):
        for root in ("a"*32,"b"*32):
            for note in ("Пиши кратко","Без эмодзи"):
                self.c.rules.observe("text",root,note)
        for task,expected in [("Напиши подробно про маяк",{"emoji"}),
                              ("Напиши про лес с эмодзи",{"short"}),
                              ("Напиши про горы. Не добавляй эмодзи",{"short","emoji"}),
                              ("Напиши про реку",{"short","emoji"})]:
            self.c.start(task,"Swarm")
            await self.c.job
            self.assertEqual({rule["family"] for rule in self.c.r["applied_rules"]},expected)
        self.assertTrue(all(x["enabled"] for x in self.c.rules.learned()))

    async def test_learned_rule_reaches_assembly_and_checks_output(self):
        for root in ("a"*32,"b"*32):
            self.c.rules.observe("text",root,"Без эмодзи")
        rendered=[]
        async def local(system,prompt,shape,*args):
            if "Дай только готовый ответ" in system:
                rendered.append(system)
                return "Парк открыт." if len(rendered)==2 else "Парк открыт. 🌳"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши сообщение об открытии парка","Swarm",selected=["Аналитик"])
        await self.c.job
        run=self.c.r
        self.assertEqual(run["state"],"Готово",run["events"][-3:])
        self.assertEqual(run["result"],"Парк открыт.")
        self.assertEqual(len(rendered),2)
        self.assertTrue(all(FAMILIES["emoji"][1] in x for x in rendered))
        self.assertIn("эмодзи",run["supervision"]["returns"][0]["reason"])
        self.assertTrue(any("эмодзи" in step for step in run["supervision"]["checks"]))
        self.c.start("Напиши сообщение об открытии парка с эмодзи","Swarm",selected=["Аналитик"])
        await self.c.job
        self.assertEqual(self.c.r["state"],"Готово")
        self.assertNotIn(FAMILIES["emoji"][1],rendered[-1])
        self.assertEqual(len(rendered),3)
        self.assertIn("🌳",self.c.r["result"])
        self.assertFalse(any("эмодзи" in step for step in self.c.r["supervision"]["checks"]))

    async def test_single_manual_role_does_not_invent_additional_requirements(self):
        task = "Напиши короткое поздравление с открытием парка"
        self.c.start(task, "Swarm", selected=["Аналитик"])
        await self.c.job
        prompt, = [p for p in self.model.prompts if "Твоя часть:" in p]
        self.assertIn(task, prompt)
        self.assertNotIn("найти расхождения", prompt)
        self.assertEqual(self.c.r["state"], "Готово")

    async def test_reject_restatement_even_if_reviewer_passed_it(self):
        from office import invalid
        self.assertFalse(invalid("Что нужно предоставить для заявки?", "Что нужно предоставить: паспорт."))
        self.assertFalse(invalid("Сохрани заголовок «Что нужно предоставить:»", "Что нужно предоставить: текст"))
        attempts=[]
        async def local(system,prompt,shape,*args):
            if "Дай только готовый ответ" in system:
                attempts.append(prompt)
                return ("Что нужно предоставить: текст короткого поздравления с открытием парка."
                        if len(attempts)==1 else "Поздравляем с открытием парка!")
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши короткое поздравление с открытием парка","Swarm",selected=["Аналитик"])
        await self.c.job
        self.assertEqual(self.c.r["result"],"Поздравляем с открытием парка!")
        self.assertEqual(len(attempts),2)
        self.assertIn("формулировку задания",attempts[-1])

    async def test_unrepaired_emoji_never_becomes_an_artifact(self):
        for root in ("a"*32,"b"*32):
            self.c.rules.observe("text",root,"Убери эмодзи")
        async def local(system,prompt,shape,*args):
            if "Дай только готовый ответ" in system:return "Новости 🚲"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши новость о велосипедах","Swarm",selected=["Автор"])
        await self.c.job
        self.assertEqual(self.c.r["state"],"Нужна доработка")
        self.assertFalse(self.c.r.get("artifact"))

    def test_announcement_cannot_replace_greeting(self):
        from office import invalid
        task = "Напиши одно короткое поздравление с открытием выставки с эмодзи"
        ad = "🎉 Открываем для вас мир искусства! 🎨"
        self.assertIn("поздравление", invalid(task, ad))
        self.assertFalse(invalid(task, "С открытием выставки! 🎨"))
        self.assertFalse(invalid(task, ad + " Поздравляем с открытием выставки!"))
        self.assertFalse(invalid(task + "\nПравка: вместо этого подготовь объявление", ad))
        self.assertFalse(invalid("Напиши анонс выставки", ad))

    def test_latest_preference_and_verbatim_content(self):
        from office_rules import overridden,final_issue
        self.assertTrue(overridden("emoji","Напиши с эмодзи"))
        self.assertFalse(overridden("emoji","Напиши с эмодзи\nПравка: Убери эмодзи"))
        self.assertTrue(overridden("emoji","Цитируй дословно «Привет 🌳»"))
        self.assertTrue(overridden("short","Напиши кратко\nУточнение: подробнее"))
        self.assertFalse(overridden("short","Напиши подробно\nУточнение: Пиши кратко"))
        self.assertFalse(final_issue(dict(final_rules=["emoji"],result="10 → 20, №3, +50%")))
        self.assertFalse(final_issue(dict(final_rules=[],result="Привет 🌳")))

    def pending(self,task='Fixture'):
        c=self.c
        key='b'*32
        path=c.output/(key+'.mp4')
        path.write_bytes(b'fixture only')
        c.r=dict(id=key,stamp=time.time(),task=task,mode='Swarm',kind='video',
                 artifact=path.name,decoded=dict(video=True,audio=True,sha256=chief.fingerprint(path)),
                 events=[],agents=[],spans=[])
        chief.start(c.r,'Заместитель')
        c.finish('Готово')
        self.assertEqual(c.r['state'],'На проверке')
        self.assertFalse(c.r['supervision']['accepted'])
        return path,dict(action='review_export',id=key,digest=c.r['source_hash'],decision='accept')

    async def test_approval_is_specific_and_atomic(self):
        from server import latest_delivery
        path,payload=self.pending()
        self.assertIsNone(await latest_delivery(self.c))
        await self.command(400,**payload,confirmed='watched')
        payload['confirmed']='watched_listened'
        await self.command(400,**{**payload,'digest':'z'*64})
        original=path.read_bytes()
        path.write_bytes(b'changed')
        await self.command(400,**payload)
        path.write_bytes(original)
        self.assertEqual((await self.command(**payload))['state'],'Готово')
        await self.command(400,**payload)
        self.assertTrue(self.c.r['supervision']['accepted'])
        self.assertEqual((await latest_delivery(self.c))["artifact"],path.name)
        path.write_bytes(b"changed after review")
        self.assertIsNone(await latest_delivery(self.c))

    async def test_replacement(self):
        import subprocess
        from movie import FF
        path,payload=self.pending()
        uri='/replacement/'+payload['id']
        async def send(data,status,digest=payload['digest']):
            headers={**self.headers,'Content-Type':'video/mp4','X-Source-Hash':digest}
            res=await self.client.post(uri,headers=headers,data=data)
            body=await res.json()
            self.assertEqual(res.status,status,body)
            return body
        await send(b'bad',400)
        note='Опять без звука. Добавь озвучку. 1 секунда, 9:16'
        await self.command(**{**payload,'decision':'return'},note=note)
        await send(path.read_bytes(),400)
        await send(b'bad',400)
        async def clip(size='90x160',duration=1,audio='sine'):
            file=path.parent.parent/'clip.mp4'
            args=[FF,'-v','error','-y','-f','lavfi','-i',f'color=blue:size={size}:rate=30:duration={duration}']
            if audio:
                args+=['-f','lavfi','-i',f'{audio}=duration={duration}','-c:a','aac']
            await asyncio.to_thread(subprocess.run,[*args,'-c:v','libx264',file],check=True)
            return file.read_bytes()
        for audio in (None,'anullsrc'):
            self.assertIn('звук',(await send(await clip(audio=audio),400))['error'])
        self.assertIn('9:16',(await send(await clip(size='160x90'),400))['error'])
        self.assertIn('длится',(await send(await clip(duration=2),400))['error'])
        data=await clip()
        await send(data,400,'0'*64)
        child=(await send(data,200))['id']
        await send(data,400)
        row=next(self.c.lineage(child))
        self.assertEqual(row['parent'],payload['id'])
        self.assertEqual(row['return_note'],note)
        self.assertEqual(row['state'],'На проверке')
        self.assertTrue(row['review_pending'])
        self.assertEqual(path.read_bytes(),b'fixture only')
        self.assertEqual((self.c.output/row['artifact']).read_bytes(),data)
        await self.command(action='review_export',id=child,decision='accept',
                           digest=row['source_hash'],confirmed='watched_listened')
        self.assertEqual(next(self.c.lineage(child))['state'],'Готово')
        self.assertEqual(next(self.c.lineage(payload['id']))['state'],'Нужна доработка')

    async def test_lookup_is_read_only(self):
        await self.command(400,action="start",mode="Swarm",task="где видос?")
        path,payload=self.pending()
        self.assertEqual(len(self.c.history()),1)
        for action in ("start","enqueue"):
            result=await self.command(action=action,mode="Swarm",task="Где мой ролик?!")
            self.assertEqual(result["show_video"],payload["id"])
        path.write_bytes(b"edited")
        await self.command(400,action="start",mode="Swarm",task="где видео?")
        self.assertEqual(len(self.c.history()),1)
        self.assertFalse(self.systems)

    async def test_observed_event(self):
        path,payload=self.pending("Создай рилс где игрок забивает буллит с озвучкой")
        payload.update(confirmed="watched_listened")
        response=await self.client.get('/runs/'+payload["id"],headers=self.headers)
        labels=(await response.json())["required_evidence"]
        self.assertEqual(len(labels),4)
        await self.command(400,**payload)
        await self.command(400,**payload,observed="0|1|3")
        self.assertTrue(self.c.r["review_pending"])
        await self.command(**payload,observed="0|1|2|3")
        self.assertEqual(self.c.r["supervision"]["observed"]["criteria"],labels)

    async def check_review_intervals(self,external):
        import json
        from movie import scene_checks
        _,payload=self.pending("Ролик, где мяч летит с озвучкой")
        key=payload["id"]
        row=next(self.c.lineage(key))
        checks=scene_checks(dict(task=row["task"],owner_return="0–1 с · мяч слева\n1–2 с · мяч справа"),2)
        if external:
            row["external_video"]=dict(checks=checks)
        else:
            row["wan_checks"]=checks
        with self.c.db:
            self.c.db.execute("UPDATE runs SET body=? WHERE id=?",(json.dumps(row),key))
        response=await self.client.get('/runs/'+key,headers=self.headers)
        labels=(await response.json())["required_evidence"]
        self.assertEqual(len(labels),4)
        self.assertIn("0–1 с · мяч слева",labels[2])
        self.assertIn("1–2 с · мяч справа",labels[3])
        await self.command(400,**payload,confirmed="watched_listened",observed="0|1|3")
        await self.command(400,**payload,confirmed="watched",observed="0|1|2|3")
        self.assertTrue(next(self.c.lineage(key))["review_pending"])
        await self.command(**payload,confirmed="watched_listened",observed="0|1|2|3")
        receipt=next(self.c.lineage(key))["supervision"]["observed"]
        self.assertEqual(receipt,dict(sha256=payload["digest"],criteria=labels))

    async def test_replacement_interval_approval(self):
        await self.check_review_intervals(True)

    async def test_wan_interval_approval(self):
        await self.check_review_intervals(False)

    async def test_return_and_upload_shorter_version(self):
        import subprocess
        from movie import FF
        original,payload=self.pending("Ролик 3 с, 9:16\n0–0,5 с · свет\n1–2 с · круг\n2–3 с · фон")
        key=payload["id"]
        payload["decision"]="return"
        failed=await self.command(400,**payload,note="Перенеси замечание 1–2 с на 0–0,5 с")
        self.assertIn("уже есть",failed["error"])
        short=await self.command(400,**payload,note="Сократи до 1 с")
        self.assertIn("интервал",short["error"])
        self.assertTrue(next(self.c.lineage(key))["review_pending"])
        note="Сократи до 1 с\nПеренеси замечание 1–2 с на 0,5–1 с\nОтмени замечание 2–3 с"
        await self.command(**payload,note=note)
        path=original.parent.parent/"replacement.mp4"
        await asyncio.to_thread(subprocess.run,[FF,"-v","error","-f","lavfi","-i","testsrc2=size=90x160:rate=30:duration=1",
            "-f","lavfi","-i","sine=duration=1","-c:a","aac","-c:v","libx264","-n",path],check=True)
        headers={**self.headers,"Content-Type":"video/mp4","X-Source-Hash":payload["digest"]}
        resp=await self.client.post("/replacement/"+key,headers=headers,data=path.read_bytes())
        body=await resp.json()
        self.assertEqual(resp.status,200,body)
        run=next(self.c.lineage(body["id"]))
        self.assertEqual(run["state"],"На проверке")
        self.assertTrue(run["decoded"]["audio"])
        self.assertFalse(run["supervision"]["accepted"])
        response=await self.client.get('/runs/'+run["id"],headers=self.headers)
        goals=(await response.json())["required_evidence"]
        self.assertEqual(len(goals),2)
        self.assertIn("0–0.5 с · свет",goals[0])
        self.assertIn("0.5–1 с · круг",goals[1])
        self.assertEqual(next(self.c.lineage(key))["owner_return"],note)
        self.assertEqual(original.read_bytes(),b"fixture only")

    async def test_return_old_export(self):
        path,payload=self.pending()
        self.c.r={'id':'f'*32}
        payload.update(decision='return')
        await self.command(400,**payload)
        await self.command(**payload,note='Слышен шум')
        self.assertEqual(self.c.r['id'],'f'*32)
        row=next(self.c.lineage(payload['id']))
        self.assertEqual(row['state'],'Нужна доработка')
        self.assertFalse(row['supervision']['accepted'])
        self.assertEqual(row['supervision']['returns'][-1]['reason'],'Слышен шум')
        self.assertEqual(row["owner_return"],"Слышен шум")
        with self.assertRaisesRegex(ValueError,"Правки"):
            self.c.retry(row["id"])
        with patch.object(self.c,"pipeline") as pipeline:
            self.c.revise(row["id"],"Замени реплику")
            await self.c.job
        self.assertEqual(self.c.r["return_note"],"Слышен шум")
        self.assertIn("Слышен шум",self.c.project_brief(current=True))

    async def test_identical_and_changed_browser(self):
        c=self.c
        async def inspect(char,parent=None,content=TEXT):
            project=source_project(content)
            c.r=dict(id=char*32,kind='site',parent=parent,task='Fixture',stamp=time.time(),
                     agents=[dict(role='Браузер')],events=[],spans=[],source_text=content,project=project)
            path=c.output/(c.r['id']+'.html')
            path.write_text(render('site',project))
            c.r['artifact']=path.name
            chief.start(c.r,'Заместитель')
            report=await studio.browser(c,path,site_data=project,search=project.get("search")=="да")
            studio.verify_site_report(project,report)
            c.r['state']=chief.close(c.output,c.r,'Готово')
            self.assertEqual(c.r['state'],'Готово')
            c.event(0,'fixture')
            return c.r
        with patch('studio.run_worker',wraps=studio.run_worker) as worker:
            a=await inspect('a')
            b=await inspect('b',a['id'])
            self.assertEqual(worker.await_count,1)
            self.assertEqual(b['browser_receipt']['reused_from'],a['id'])
            self.assertTrue(all((c.output/f['image']).is_file() for f in b['frames']))
            (c.output/b['frames'][0]['image']).write_bytes(b'changed')
            d=await inspect('d',b['id'])
            self.assertEqual(worker.await_count,2)
            await inspect('e',d['id'],TEXT.replace('пятницу','среду'))
            self.assertEqual(worker.await_count,3)
