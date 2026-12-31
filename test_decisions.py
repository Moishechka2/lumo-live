"""Deputy decisions with isolated SQLite and deterministic local test doubles."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chief
from office_rules import FAMILIES, final_issue, style_answers, style_context
from core import Core, PLAN, REVIEW
from test_lumo import Model


class Decisions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'isolated.sqlite'
        self.enterContext(patch('core.metrics',return_value={'parallel':True}))
        self.model=Model()
        self.c=Core(self.path,None,self.model)

    async def asyncTearDown(self):
        await self.c.shutdown()
        self.c.close()

    async def answer(self,note):
        self.assertEqual(self.c.r['state'],'Вопрос')
        self.c.respond('reply',self.c.r['id'],note)
        await self.c.job

    async def test_reply_beats_rule_through_pause_then_revision_restores_it(self):
        reached=asyncio.Event()
        paused=True
        assembled=[]
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system and "Ответ пользователя:" not in prompt:
                return "ВОПРОС: Добавить эмодзи?"
            if "Дай только готовый ответ" in system:
                if paused:
                    reached.set()
                    await asyncio.Event().wait()
                assembled.append((system,prompt))
                return "Маяк 🌊" if len(assembled)==1 else "Маяк"
            return await self.model(system,prompt,shape,*args)
        c=self.c
        c.model=local
        for root in ("a"*32,"b"*32):
            for note in ("Без эмодзи","Пиши кратко"):
                c.rules.observe("text",root,note)
        c.start("Напиши подпись к фото маяка","Swarm",selected=["Автор"])
        await c.job
        key=c.r["id"]
        c.reply_worker(key,c.r["team_questions"][0]["id"],"Да!")
        await asyncio.wait_for(reached.wait(),2)
        await c.control("pause",key)
        await c.shutdown()
        c.close()
        paused=False
        self.c=c=Core(self.path,None,local)
        await c.control("resume",key)
        await c.job
        self.assertEqual(c.r["state"],"Готово",c.r["events"][-3:])
        self.assertEqual(c.r["result"],"Маяк 🌊")
        self.assertEqual(len(assembled),1)
        self.assertNotIn(FAMILIES["emoji"][1],assembled[0][0])
        self.assertIn(FAMILIES["short"][1],assembled[0][0])
        self.assertTrue(any("есть эмодзи" in step for step in c.r["supervision"]["checks"]))
        c.revise(key,"Сделай тон теплее")
        await c.job
        self.assertEqual(c.r["state"],"Нужна доработка")
        self.assertFalse(c.r.get("artifact"))
        self.assertEqual(len(assembled),3)
        c.revise(c.r["id"],"Без эмодзи")
        await c.job
        self.assertEqual(c.r["state"],"Готово")
        self.assertIn(FAMILIES["emoji"][1],assembled[-1][0])
        self.assertEqual(c.previous_answer("Нужны ли эмодзи?")[1],"Нет")
        self.assertEqual([x["examples"] for x in c.rules.learned()], [3,2])

    async def test_review_answer_does_not_change_other_projects(self):
        prompts=[]
        async def local(system,prompt,shape,*args):
            if "Дай только готовый ответ" in system:
                prompts.append(system)
            if shape==REVIEW and len(prompts)==1:
                return dict(verdict="FAIL", reason="ВОПРОС: Нужны ли ссылки на источники?")
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        for root in ("c"*32,"d"*32):
            self.c.rules.observe("text",root,"Укажи источники")
        self.c.start("Напиши заметку про чай","Swarm",selected=["Автор"])
        await self.c.job
        await self.answer("Нет")
        self.assertEqual(self.c.r["state"],"Готово")
        self.c.start("Напиши заметку про кофе","Swarm",selected=["Автор"])
        await self.c.job
        self.assertEqual([FAMILIES["cite"][1] in p for p in prompts],[True,False,True])

    def test_scoped_style_replies(self):
        pairs=[["Написать подробно?","Да"],["Нужно вступление?","нет."],
               ["Объяснить простым языком?","Да"],["Нужны источники?","Нет"],
               ["Подскажите, добавить эмодзи?","Да!"]]
        base=dict(answers=pairs)
        expected={"short":True,"no_intro":False,"plain":True,"cite":False,"emoji":True}
        self.assertEqual(style_answers([base]),expected)
        change=dict(revision="Пиши кратко, без эмодзи.")
        expected.update(emoji=False,short=False)
        self.assertEqual(style_answers([base,change]),expected)
        self.assertEqual(style_answers([base,change,dict(retry_of="b")]),expected)
        self.assertEqual(style_answers([base,dict(replaced_brief=True)]),{})
        self.assertEqual(style_answers([base,dict(revision="Процитируй дословно «Волна 🌊»")]).get("emoji"),None)
        for question in ("Не добавлять эмодзи?", "Добавить эмодзи или ссылки?",
                         "Добавить эмодзи в заголовок?", "Нужны ли эмодзи? Добавить вступление?"):
            self.assertEqual(style_answers([dict(answers=[[question,"Да"]])]),{})
        self.assertEqual(style_answers([dict(answers=[["Добавить эмодзи?","Да, только в цитате"]])]),{})
        self.assertNotIn("Добавь эмодзи",style_context(expected))
        self.assertFalse(style_answers([base,dict(revision="Теперь напиши без эмодзи")])["emoji"])

    def test_icons_are_not_a_substitute_for_missing_words(self):
        run=dict(task="Напиши поздравление",style_choices={"emoji":True})
        for text in ("Пусть книги приносят радость и 📚✨.", "Выберите билет или 🎫"):
            self.assertIn("слов",final_issue(dict(run,result=text)))
        for text in ("Радость и вдохновение! 📚", "📚 и ✨", "С праздником! 🌳"):
            self.assertFalse(final_issue(dict(run,result=text)))
        run.update(task="Замени последнее слово эмодзи")
        self.assertFalse(final_issue(dict(run,result="Выберите билет или 🎫")))

    def test_multiple_format_answers_are_scoped(self):
        question="Нужны ли ссылки на источники?"
        base=dict(answers=[[question,"Нет, но добавь эмодзи."]])
        on=dict(emoji=True,cite=False)
        off=dict(emoji=False,cite=True)
        self.assertEqual(style_answers([base]),on)
        for reply in ("Да, без эмодзи", "Да. Убери эмодзи.", "С источниками и без эмодзи"):
            self.assertEqual(style_answers([dict(answers=[[question,reply]])]),off)
        change=dict(revision="Теперь без эмодзи и со ссылками на источники")
        self.assertEqual(style_answers([base,change]),off)
        self.assertEqual(style_answers([base,dict(revision="Без ссылок и эмодзи")]),dict(emoji=False,cite=False))
        self.assertEqual(style_answers([base,dict(revision="С эмодзи и ссылками")]),dict(emoji=True,cite=True))
        self.assertEqual(style_answers([base,dict(revision="Сделай тон теплее")]),on)
        self.assertEqual(style_answers([base,dict(replaced_brief=True)]),{})
        for reply in ("Да, только в конце", "Да, но не в этой версии", "Нет, если нет места", "Да, только без эмодзи в заголовке"):
            self.assertEqual(style_answers([dict(answers=[[question,reply]])]),{},reply)
        self.assertEqual(style_answers([dict(answers=[["Добавить ссылки и эмодзи?","Да"]])]),{})

    async def test_reviewer_reopens_only_conflicting_parts_after_restart(self):
        calls=[]
        prompts=[]
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system:
                role=next(k for k in ("Автор","Аналитик","Редактор") if "Ты "+k+"." in system)
                calls.append(role)
                if role=="Автор" and "Без эмодзи." not in prompt:return "Мост 🌉"
                if role=="Редактор" and "Без ссылок на источники." not in prompt:return "Мост https://example.org/bridge"
                return "Берег"
            if "Дай только готовый ответ" in system:
                prompts.append(prompt)
                return "Вечер на берегу" if len(prompts)>1 else "Мост 🌉 https://example.org/bridge"
            if shape==REVIEW and len(prompts)==1:
                return dict(verdict="FAIL",reason="ВОПРОС: Нужны ли ссылки на источники?")
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши подпись к фотографии берега","Swarm",selected=["Автор","Аналитик","Редактор"])
        await self.c.job
        self.assertEqual(self.c.r["asked_by"],"Проверяющий")
        self.c.close()
        self.c=Core(self.path,None,local)
        await self.answer("Нет, и без эмодзи")
        self.assertEqual(self.c.r["state"],"Готово")
        self.assertEqual(self.c.r["style_choices"],dict(cite=False,emoji=False))
        self.assertEqual(calls.count("Аналитик"),1)
        self.assertEqual(calls.count("Редактор"),2)
        self.assertEqual(calls.count("Автор"),2)
        self.assertNotIn("🌉",prompts[-1])
        self.assertNotIn("https://",prompts[-1])
        self.assertEqual(self.c.rules.learned(),[])

    async def test_one_reply_resolves_only_matching_worker_questions(self):
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system and not self.c.r.get("answers"):
                if "Ты Автор." in system:return "ВОПРОС: Добавить эмодзи?"
                if "Ты Редактор." in system:return "ВОПРОС: Нужны ли ссылки на источники?"
                return "ВОПРОС: Для кого текст?"
            if "Дай только готовый ответ" in system:
                self.assertIn("Без ссылок на источники.",prompt)
                self.assertIn("Добавь эмодзи к полным",prompt)
                return "Берег на рассвете 🌊"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши подпись к фотографии берега","Swarm",selected=["Автор","Аналитик","Редактор"])
        await self.c.job
        key=self.c.r["id"]
        questions={q["role"]:q["id"] for q in self.c.r["team_questions"]}
        self.c.reply_worker(key,questions["Редактор"],"Нет, но добавь эмодзи")
        self.assertEqual([q["role"] for q in self.c.r["team_questions"]],["Аналитик"])
        self.assertEqual(len(self.c.r["answers"]),1)
        with self.assertRaises(ValueError):
            self.c.reply_worker(key,questions["Автор"],"Нет")
        self.c.close()
        self.c=Core(self.path,None,local)
        self.c.reply_worker(key,questions["Аналитик"],"Для семьи")
        await self.c.job
        self.assertEqual(self.c.r["state"],"Готово",self.c.r["events"][-3:])
        self.assertEqual(self.c.r["style_choices"],dict(cite=False,emoji=True))
        self.assertEqual(len(self.c.r["answers"]),2)
        self.assertEqual(self.c.previous_answer("Нужны эмодзи?")[1],"Да")

    async def test_reviewer_refusal_checks_final_text_even_with_emoji(self):
        attempts=[]
        async def local(system,prompt,shape,*args):
            if "Дай только готовый ответ" in system:
                attempts.append(prompt)
                return "Зимний лес 🌲 https://example.org/tree"
            if shape==REVIEW and len(attempts)==1:
                return dict(verdict="FAIL",reason="ВОПРОС: Добавить эмодзи?")
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши подпись к фотографии леса","Swarm",selected=["Автор"])
        await self.c.job
        await self.answer("Да, но без ссылок")
        self.assertEqual(self.c.r["state"],"Нужна доработка")
        self.assertEqual(len(attempts),3)
        self.assertNotIn("artifact",self.c.r)
        self.assertIn("ссылк",self.c.r["review_failure"])
        self.assertIn(self.c.r["review_failure"],attempts[-1])

    async def test_two_staff_answers_pause_and_independent_digest_versions(self):
        import radar,time
        now=int(time.time())
        url="https://example.org/fixture"
        row=dict(id="a"*16,title="Blender motion test",published=now,detail="A test",url=url)
        feed=dict(checked=now,rows=[row],failed=False)
        radar.save(self.c,dict(feeds={"Blender":feed},attempt=now,films=[]))
        reached=asyncio.Event()
        waiting=True
        roles=[]
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system:
                roles.append("Автор" if "Ты Автор." in system else "Аналитик")
                if roles[-1]=="Автор" and not self.c.r.get("answers") and not self.c.r.get("parent"):
                    return "ВОПРОС: Добавить эмодзи?"
            if "Дай только готовый ответ" in system:
                if waiting and len(self.c.r.get("answers",[]))==2:
                    reached.set()
                    await asyncio.Event().wait()
                return "[1] В Blender тестируют движение." + (" 🎥" if "Добавь эмодзи к полным" in prompt else "")
            if shape==REVIEW and len(self.c.r.get("answers",[]))==1:
                return dict(verdict="FAIL",reason="ВОПРОС: Нужны ли ссылки на источники?")
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Покажи тренды анимации","Swarm",selected=["Автор","Аналитик"])
        await self.c.job
        root=self.c.r["id"]
        await self.answer("Да")
        self.assertEqual(self.c.r["asked_by"],"Проверяющий")
        self.c.respond("reply",root,"Нет")
        await asyncio.wait_for(reached.wait(),2)
        await self.c.control("pause",root)
        await self.c.shutdown()
        self.c.close()
        waiting=False
        self.c=Core(self.path,None,local)
        await self.c.control("resume",root)
        await self.c.job
        def verify(show):
            run=self.c.r
            self.assertEqual(run["state"],"Готово",run.get("review_failure"))
            self.assertEqual(run["style_choices"],dict(cite=show,emoji=not show))
            self.assertEqual(run["signal_refs"],[1])
            page=(self.c.output/run["artifact"]).read_text()
            self.assertEqual(url in page,show)
            self.assertEqual("🎥" in page,not show)
            return page
        original=verify(False)
        self.assertEqual(roles.count("Аналитик"),1)
        self.assertEqual(roles.count("Автор"),2)
        self.c.revise(root,"Без эмодзи и с источниками")
        await self.c.job
        verify(True)
        self.c.revise(root,"Сделай тон теплее")
        await self.c.job
        verify(False)
        self.assertEqual((self.c.output/(root+".html")).read_text(),original)
        self.assertFalse(self.c.rules.learned())

    async def test_repeat_question_accepts_a_changed_binary_answer(self):
        requests=[]
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system:
                requests.append(prompt)
                if len(requests)<=3:
                    return "ВОПРОС: Добавить эмодзи?" if len(requests)==1 else "ВОПРОС: Нужны ли эмодзи?"
            if "Дай только готовый ответ" in system:
                return "Летнее утро"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши заголовок о лете","Swarm",selected=["Автор"])
        await self.c.job
        await self.answer("Да")
        self.assertEqual(self.c.r["state"],"Вопрос")
        self.assertIn("Нужны ли эмодзи?",self.c.r["question"])
        await self.answer("Нет")
        self.assertEqual(self.c.r["style_choices"],{"emoji":False})
        self.assertEqual(self.c.r["state"],"Готово")

    async def test_negative_answer_rejects_stale_icons_after_worker_question(self):
        calls=[]
        async def local(system,prompt,shape,*args):
            if "Выполни только свою часть" in system:
                role=next(k for k in ("Автор","Редактор","Аналитик") if "Ты "+k+"." in system)
                calls.append(role)
                if role=="Автор":
                    return "Берег" if "Без эмодзи." in prompt else "Берег 🌊"
                if role=="Редактор" and "Ответ пользователя:" not in prompt:
                    return "ВОПРОС: Нужны ли эмодзи?"
                return "Ветер"
            if "Дай только готовый ответ" in system:
                self.assertNotIn("🌊",prompt.split("Материалы команды:")[-1])
                return "Берег и ветер"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши подпись к фотографии берега","Swarm",selected=["Автор","Редактор","Аналитик"])
        await self.c.job
        await self.answer("Нет")
        self.assertEqual(self.c.r["state"],"Готово",self.c.r["events"][-3:])
        self.assertEqual(calls.count("Автор"),2)
        self.assertEqual(calls.count("Аналитик"),1)
        self.assertEqual(self.c.rules.learned(),[])

    async def test_conflict_after_reopen_and_revision(self):
        self.c.start('Напиши приглашение.\nЦель: ?\nСпособ: письмо\nСпособ: открытка\nКритерий приёмки: уточнить','Swarm')
        await self.c.job
        self.assertEqual(self.c.r['decision_field'],'goal')
        await self.answer('Встреча выпускников')
        self.assertIn('письмо',self.c.r['question'])
        self.assertIn('открытка',self.c.r['question'])
        self.c.close()
        self.c=Core(self.path,None,self.model)
        await self.answer('Открытка')
        self.assertEqual(self.c.r['decision_field'],'acceptance')
        self.assertFalse(self.model.prompts)
        await self.answer('Указать дату 1 мая')
        r=self.c.r
        self.assertEqual(r['state'],'Готово',r['events'][-3:])
        self.assertEqual(r['agreed'],{'goal':'Встреча выпускников','method':'Открытка','acceptance':'Указать дату 1 мая'})
        self.model.prompts.clear()
        self.c.revise(r['id'],'Способ: письмо')
        await self.c.job
        self.assertEqual(self.c.r['agreed']['method'],'письмо')
        self.assertTrue(self.model.prompts)
        for p in self.model.prompts:
            self.assertIn('Способ: письмо',p.split('Действующие решения')[-1])
            self.assertIn('Указать дату 1 мая',p)
        self.c.start('Напиши текст про маяк','Swarm')
        await self.c.job
        self.assertNotIn('Встреча выпускников',self.model.prompts[-1])

    async def test_reviewer_doubt_is_not_a_pass(self):
        reviews=0
        prompts=[]
        async def local(system,prompt,shape,*args):
            nonlocal reviews
            prompts.append(prompt)
            if shape==REVIEW:
                reviews+=1
                if reviews==1:
                    return dict(verdict='PASS',reason='ВОПРОС: Кому адресовано письмо?')
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start('Составь письмо о встрече','Swarm')
        await self.c.job
        self.assertEqual(self.c.r['asked_by'],'Проверяющий')
        self.assertNotIn('artifact',self.c.r)
        self.assertFalse(self.c.r['result'])
        draft=self.c.r['review_draft']
        self.c.close()
        self.c=Core(self.path,None,local)
        prompts.clear()
        await self.answer('Только учителям')
        self.assertEqual(self.c.r['state'],'Готово')
        self.assertEqual(reviews,2)
        self.assertEqual(len(prompts),len(self.c.r['crew'])+3)
        for prompt in prompts:
            self.assertIn(draft,prompt)
            self.assertIn('Только учителям',prompt)

    async def test_deputy_relays_existing_answer_before_asking_again(self):
        calls=[]
        async def local(system,prompt,shape,*args):
            if shape==PLAN:
                calls.append((system,prompt))
                if len(calls)<3:
                    return dict(task1='ВОПРОС: Где встреча?',task2='Заголовок',role1='Автор',role2='Редактор')
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start('Напиши приглашение на встречу','Swarm')
        await self.c.job
        await self.answer('У музея')
        r=self.c.r
        self.assertEqual(len(calls),3)
        self.assertIn('У музея',calls[-1][1])
        self.assertIn('уже есть',calls[-1][0])
        self.assertEqual(r['state'],'Готово')
        self.assertEqual(len(r['answers']),1)

    async def test_team_rephrases_share_one_answer_but_time_stays_open(self):
        requests=[]
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system:
                role="Автор" if "Ты Автор." in system else "Редактор"
                requests.append((role,prompt))
                if "Зал 314" not in prompt:
                    return "ВОПРОС: " + ("Где встреча?" if role=="Автор" else "Подскажите, где пройдёт встреча?")
                if role=="Редактор" and "09:15" not in prompt:
                    if "Связанный вопрос и ответ" not in prompt:
                        return "ВОПРОС: Где состоится встреча?"
                    return "ВОПРОС: Во сколько начнётся встреча?"
            if shape is None and "Материалы команды:" in prompt:
                self.assertIn("Зал 314",prompt)
                self.assertIn("09:15",prompt)
                return "Зал 314, начало в 09:15."
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start('Напиши приглашение на встречу','Swarm',selected=['Автор','Редактор'])
        await self.c.job
        questions=self.c.r["team_questions"]
        self.assertEqual(len(questions),1)
        self.assertEqual(len(questions[0]["members"]),2)
        self.c.reply_worker(self.c.r["id"],questions[0]["id"],"Зал 314")
        await self.c.job
        self.assertEqual(self.c.r['question'],"Во сколько начнётся встреча?")
        self.assertEqual(self.c.r['asked_by'],'Редактор')
        self.assertIn("Автор",self.c.r["team_material"])
        self.assertEqual(sum("Связанный вопрос и ответ" in p for _,p in requests),1)
        self.c.close()
        self.c=Core(self.path,None,local)
        requests.clear()
        await self.answer('09:15')
        self.assertEqual(self.c.r["state"],"Готово")
        self.assertEqual([role for role,_ in requests],["Редактор"])
        self.assertIn("Зал 314",requests[0][1])
        self.assertIn("09:15",requests[0][1])

    async def test_late_answer_reopens_only_conflicting_part_after_restart(self):
        requests=[]
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system:
                role=next(name for name in ("Автор","Редактор","Копирайтер") if "Ты "+name+"." in system)
                requests.append(role)
                if role=="Автор":
                    return "Встреча в зале № 207." if "Зал 207" in prompt else "Встреча в зале 314."
                if role=="Редактор":
                    return "Место подтверждено." if "Зал 207" in prompt else "ВОПРОС: Где встреча?"
                return "Приходите всей семьёй."
            if shape is None and "Материалы команды:" in prompt:
                self.assertNotIn("314",prompt.split("Материалы команды:")[-1])
                self.assertIn("Приходите всей семьёй.",prompt)
                return "Зал 207. Приходите всей семьёй."
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши приглашение на встречу","Swarm",selected=["Автор","Редактор","Копирайтер"])
        await self.c.job
        row=self.c.r
        self.assertEqual(set(row["team_material"]),{"Автор","Копирайтер"})
        self.c.close()
        self.c=Core(self.path,None,local)
        self.c.reply_worker(row["id"],row["team_questions"][0]["id"],"Зал 207")
        await self.c.job
        self.assertEqual(self.c.r["state"],"Готово",self.c.r["events"][-3:])
        self.assertEqual(requests.count("Автор"),2)
        self.assertEqual(requests.count("Копирайтер"),1)
        self.assertNotIn("314",str(self.c.r["team_material"]))
        self.assertEqual(self.c.r["supervision"]["returns"][0]["role"],"Автор")

    async def test_time_correction_blocks_false_pass(self):
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system:
                if "09:15" not in prompt:return "ВОПРОС: Во сколько начнётся встреча?"
                return "Начало в 09:15."
            if shape is None:return "Начало в 08:15."
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши приглашение на встречу в 08:15","Swarm",selected=["Автор"])
        await self.c.job
        await self.answer("09:15")
        self.assertEqual(self.c.r["state"],"Нужна доработка")
        self.assertIn("09:15",self.c.r["review_failure"])
        self.assertFalse(self.c.r.get("artifact"))

    async def test_still_conflicting_worker_cannot_reach_assembly(self):
        merged=[]
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system:
                if "Ты Автор." in system:return "Приходите 9 мая."
                return "Праздничная встреча." if "8 мая" in prompt else "ВОПРОС: Какая дата встречи?"
            merged.append(prompt)
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши приглашение на встречу","Swarm",selected=["Автор","Редактор"])
        await self.c.job
        await self.answer("8 мая")
        self.assertEqual(self.c.r["state"],"Нужна доработка")
        self.assertEqual(merged,[])
        self.assertIn("8 мая",self.c.r["review_failure"])
        self.assertFalse(self.c.r.get("artifact"))

    async def test_time_correction_can_pass_without_original_time(self):
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system:
                if "09:15" not in prompt:return "ВОПРОС: Во сколько начнётся встреча?"
                return "Начало в 9:15."
            if shape is None:return "Встречаемся в 9:15."
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши приглашение на встречу в 08:15","Swarm",selected=["Автор"])
        await self.c.job
        await self.answer("09:15")
        self.assertEqual(self.c.r["state"],"Готово",self.c.r["events"][-3:])
        self.assertIn("08:15",self.c.r["task"])
        self.assertNotIn("08:15",self.c.r["result"])
        self.assertEqual(self.model.reviews,1)

    async def test_meeting_reply_reaches_coworker(self):
        async def local(system,prompt,shape,*args):
            if shape is None and "Для соседей" in prompt:
                if "Выполни только свою часть" in system:
                    self.assertIn("Начало встречи — 09:15",prompt)
                    return "Зал 314, начало в 09:15."
                return "Уважаемые соседи! Зал 314, начало в 08:15."
            if "Выполни только свою часть" in system:
                if "Ты Автор." in system:return "ВОПРОС: Где встреча?"
                if "Ты Редактор." in system:return "ВОПРОС: Во сколько встреча?"
                return "ВОПРОС: Для кого текст?"
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start("Напиши приглашение на встречу","Swarm",selected=["Автор","Аналитик","Редактор"])
        await self.c.job
        key=self.c.r["id"]
        ids={q["role"]:q["id"] for q in self.c.r["team_questions"]}
        self.c.reply_worker(key,ids["Автор"],"Зал 314, начало в 09:15")
        self.assertEqual([q["role"] for q in self.c.r["team_questions"]],["Аналитик"])
        self.assertEqual(self.c.previous_answer("Во сколько начнётся встреча?")[1],"09:15")
        self.c.close()
        self.c=Core(self.path,None,local)
        with self.assertRaises(ValueError):
            self.c.reply_worker(key,ids["Редактор"],"10:00")
        row=next(self.c.lineage(key))
        self.assertEqual(len(row["answers"]),1)
        self.assertEqual(chief.meeting_updates(row)["meeting.time"],"09:15")
        self.c.reply_worker(key,ids["Аналитик"],"Для соседей")
        await self.c.job
        self.assertEqual(self.c.r["state"],"Нужна доработка",self.c.r["events"][-3:])
        self.assertIn("09:15",self.c.r["review_failure"])
        self.assertFalse(self.c.r.get("artifact"))

    def test_combined_meeting_fields(self):
        row=dict(task="Анонс встречи",answers=[["Где встреча?","Зал 314, 5 мая в 09:15."]])
        self.assertEqual(chief.meeting_updates(row),{
            "meeting.place":"Зал 314","meeting.date":"5 мая","meeting.time":"09:15"})
        self.assertFalse(chief.meeting_updates(dict(row,task="Анонс встречи, регистрация до 9:00")))
        self.assertFalse(chief.meeting_updates(dict(row,task="Анонс на две встречи")))
        for reply in ("Зал 314, регистрация в 09:15","Зал 314, 9:15, 11:00",
                      "Зал 314, 31 февраля в 09:15",
                      "Зал 314, в 09:15 или 11:00","5 мая в 09:15","Зал 314, до 09:15"):
            self.assertFalse(chief.meeting_updates(dict(row,answers=[["Где встреча?",reply]])),reply)
        row["answers"].append(["Во сколько встреча?","10:30"])
        self.assertEqual(chief.meeting_updates(row,latest_only=True),{"meeting.time":"10:30"})
        self.assertTrue(chief.meeting_issue("Зал 314, 5 мая в 09:15",chief.meeting_updates(row)))

    def test_scoped_updates(self):
        row=dict(task="Анонс встречи",answers=[["Где встреча?","Зал 2"],["Какая дата встречи?","5 марта"]])
        values=chief.meeting_updates(row)
        self.assertEqual(values,{"meeting.place":"Зал 2","meeting.date":"5 марта"})
        self.assertFalse(chief.meeting_issue("В зале №2. 05 марта.",values,final=True))
        self.assertFalse(chief.meeting_issue("Участие с 10 лет, телефон 314.",values))
        for conflict in ("Зал 23","Зал 2А","Кабинет 2","6 марта"):
            self.assertTrue(chief.meeting_issue(conflict,values))
        self.assertFalse(chief.meeting_updates(dict(row,task="Анонс встречи. Регистрация до 2 марта.")))
        self.assertFalse(chief.meeting_updates(dict(row,task="Напиши рассказ о встрече")))
        for q,a in (("Где встреча с редактором?","Зал 3"),("Где встреча?","Зал 3 или 4"),
                    ("Во сколько встреча?","9:00–12:00"),("Где встреча?","Не зал 2")):
            self.assertFalse(chief.meeting_updates(dict(row,answers=[[q,a]])))
        follow=dict(row,answers=row["answers"]+[["Подтвердите место","Кабинет 4"]],answer_origins={"2":"Где встреча?"})
        self.assertEqual(chief.meeting_updates(follow)["meeting.place"],"Кабинет 4")
        other=dict(row,answers=row["answers"]+[["Другие условия?","Пока не указывай зал 2"]])
        self.assertNotIn("meeting.place",chief.meeting_updates(other))

    async def test_unresolved_followup_replaces_previous_answer_after_restart(self):
        calls=[]
        async def local(system,prompt,shape,*args):
            if shape==PLAN:
                calls.append(prompt)
                if len(calls)<5:
                    q="Кто адресат письма?" if len(calls)==1 else "Кому адресовано письмо?"
                    return dict(task1='ВОПРОС: '+q,task2='Заголовок',role1='Автор',role2='Редактор')
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start('Напиши письмо о встрече','Swarm')
        await self.c.job
        await self.answer('Пока не знаю')
        self.assertEqual(len(calls),3)
        self.assertEqual(self.c.r["state"],"Вопрос")
        self.assertIn("Пока не знаю",self.c.r["question"])
        self.assertIn("Кому адресовано письмо",self.c.r["question"])
        self.c.close()
        self.c=Core(self.path,None,local)
        await self.answer("Только наставникам")
        self.assertEqual(self.c.r["state"],"Готово")
        self.assertEqual(len(calls),5)
        self.assertIn("Только наставникам",calls[-1].splitlines()[0])
        self.assertNotIn("Пока не знаю",calls[-1].splitlines()[0])
        self.assertEqual(self.c.previous_answer("Для кого письмо?")[1],"Только наставникам")

    async def test_reviewer_doubt_after_worker_reply_is_still_checked(self):
        reviews=[]
        async def local(system,prompt,shape,*args):
            if shape is None and "Выполни только свою часть" in system and "Наставникам" not in prompt:
                return "ВОПРОС: Кому адресовано письмо?"
            if shape==REVIEW:
                reviews.append(prompt)
                if len(reviews)==1:
                    return dict(verdict='PASS',reason='ВОПРОС: Для кого это письмо?')
                return dict(verdict='FAIL',reason='ВОПРОС: Для кого приглашение?')
            return await self.model(system,prompt,shape,*args)
        self.c.model=local
        self.c.start('Напиши письмо о встрече','Swarm',selected=['Автор'])
        await self.c.job
        await self.answer("Наставникам")
        self.assertEqual(len(reviews),2)
        self.assertEqual(self.c.r["state"],"Вопрос")
        self.assertEqual(self.c.r["asked_by"],"Проверяющий")
        self.assertEqual(self.c.r["question"],"Для кого приглашение?")
        self.assertFalse(self.c.r["result"])
        self.assertNotIn("artifact",self.c.r)

    def test_scoped_question_equivalence_and_retired_branch(self):
        key=chief.question_key
        self.assertEqual(key("Где пройдёт встреча?"),key("Скажите, пожалуйста, где состоится встреча?"))
        for pair in [
            ("Где встреча?", "Где встреча с редактором?"),
            ("Где встреча?", "Где встреча? Во сколько?"),
            ("Где встреча?", "Когда встреча?"),
            ("Какая дата встречи?", "Во сколько встреча?"),
            ("Для кого письмо?", "Для кого приглашение?"),
            ("Какой зал 1.2?", "Какой зал 12?"),
            ("Укажите 20%?", "Укажите 20?"),
            ("Какова цель задачи?", "Какова цель второй задачи?"),
        ]:
            self.assertNotEqual(key(pair[0]),key(pair[1]))
        older={"answers":[["Где встреча?","Парк"]]}
        self.assertIsNone(chief.prior_answer("Где будет встреча?",[{"replaced_brief":True},older]))
        self.assertEqual(chief.prior_answer("Где будет встреча?",[{},older])[1],"Парк")

    async def test_latest_rejection_survives_retry(self):
        reasons=iter(['Сократи введение','Нет даты'])
        async def reject(system,prompt,shape,*args):
            if shape==REVIEW:
                return dict(verdict='FAIL',reason=next(reasons))
            return await self.model(system,prompt,shape,*args)
        self.c.model=reject
        self.c.start('Напиши приглашение на встречу','Autopilot')
        await self.c.job
        old=self.c.r
        self.assertEqual(old['state'],'Нужна доработка')
        self.assertEqual(old['supervision']['returns'][-1]['reason'],'Нет даты')
        self.model.prompts.clear()
        self.c.model=self.model
        self.c.retry(old['id'])
        await self.c.job
        self.assertEqual(self.c.r['state'],'Готово')
        self.assertIn('Нет даты',self.model.prompts[-1])
