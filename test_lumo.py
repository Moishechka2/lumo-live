import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from core import PLAN, REVIEW, Core, office_tasks
from office import invalid, schedule_error
from server import HOST, build


class Model:
    def __init__(self):
        self.peak = self.active = self.reviews = 0
        self.fail = 0
        self.prompts = []
        self.delay = 0.01
        self.worker_gate = None

    async def __call__(self, system, prompt, shape, limit, update):
        self.prompts.append(prompt)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.worker_gate and shape is None:
                await self.worker_gate.wait()
            await asyncio.sleep(self.delay)
            if shape == PLAN:
                return {
                    "role1": "Автор",
                    "task1": "Заголовок",
                    "role2": "Редактор",
                    "task2": "Текст",
                }
            if shape == REVIEW:
                self.reviews += 1
                return {
                    "verdict": "FAIL" if self.reviews <= self.fail else "PASS",
                    "reason": "Проверка формата",
                }
            update("Материал")
            return "Материал " + str(self.reviews)
        finally:
            self.active -= 1


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.db"
        self.m = Model()
        self.c = Core(self.path, None, self.m)
        self.flag = patch("core.metrics", return_value={"parallel": True})
        self.flag.start()

    async def asyncTearDown(self):
        self.flag.stop()
        if self.c.occupied():
            await self.control("stop")
        self.c.close()
        self.tmp.cleanup()

    async def control(self, action, note=""):
        await self.c.control(action, self.c.r["id"], note)

    async def wait(self, state):
        async with asyncio.timeout(2):
            while self.c.r["state"] != state:
                await asyncio.sleep(0.003)

    async def test_parallel_repair(self):
        self.m.fail = 1
        self.c.start("Задача", "Swarm", "Кратко")
        await self.c.job
        self.assertEqual(self.m.peak, 2)
        edges = [(s["sources"], s["i"]) for s in self.c.r["spans"] if s.get("sources")]
        self.assertIn(([1, 2], 0), edges)
        self.assertIn(([3], 0), edges)
        self.assertEqual(edges.count(([0], 3)), 2)
        self.assertEqual(self.c.r["done"], 7)
        self.assertEqual(self.c.r["state"], "Готово")
        self.assertIn("Проверка формата", self.m.prompts[-2])
        self.assertEqual(self.c.r["draft"], "Материал 0")
        self.assertEqual(self.c.r["result"], "Материал 1")
        self.c.close()
        self.c = Core(self.path, None, self.m)
        self.assertEqual(self.c.memory(), "Кратко")
        self.assertEqual(self.c.history()[0]["state"], "Готово")
        self.assertTrue(all("Кратко" in p for p in self.m.prompts))

    async def test_fail_closed(self):
        self.m.fail = 2
        self.c.start("Задача", "Autopilot")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Нужна доработка")
        self.assertEqual(self.m.peak, 1)

    async def test_limit(self):
        with patch("core.metrics", return_value={"parallel": False}):
            self.c.start("Текст", "Swarm")
            await self.c.job
            self.assertEqual(self.m.peak, 1)

    async def test_confirmation(self):
        for mode, task in [
            ("Assistant", "Текст"),
            ("Swarm", "Опубликуй текст"),
            ("Autopilot", "Купи кофе"),
            ("Swarm", "Удали документ"),
        ]:
            self.c.start(task, mode)
            await self.wait("Подтверждение")
            self.assertEqual(self.c.r["done"], 1)
            await self.control("approve")
            await self.c.job
            self.assertEqual(
                self.c.r["state"], "Готово" if task == "Текст" else "Черновик"
            )

    async def test_pause_resume_edit_stop(self):
        async def wait_active(count):
            async with asyncio.timeout(2):
                while self.m.active != count:
                    await asyncio.sleep(0.002)

        self.m.worker_gate = asyncio.Event()
        self.c.start("Текст", "Swarm")
        await wait_active(2)
        self.assertEqual(self.m.active, 2)
        await self.control("pause")
        await wait_active(0)
        self.assertEqual(self.m.active, 0)
        self.assertEqual(self.c.r["done"], 1)
        await self.control("resume")
        await wait_active(2)
        self.assertEqual(self.m.active, 2)
        initial = self.c.r["id"]
        await self.control("edit", "коротко")
        self.assertEqual(self.c.r["parent"], initial)
        second = self.c.r["id"]
        await self.control("edit", "без вступления")
        self.assertEqual(
            [x["id"] for x in self.c.lineage(self.c.r["id"])],
            [self.c.r["id"], second, initial],
        )
        self.assertIn("коротко", self.c.project_brief())
        self.assertIn("коротко", self.c.r["task"])
        self.assertEqual(self.c.history()[1]["state"], "Остановлено")
        await self.control("stop")
        self.assertEqual(self.c.r["state"], "Остановлено")
        self.assertEqual(self.m.active, 0)

    async def test_error(self):
        async def broken(*a):
            raise TimeoutError()

        self.c.model = broken
        self.c.start("Команда", "Swarm")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Ошибка")
        self.assertFalse(self.c.r["result"])

    async def test_recovery(self):
        self.c.start("Задача", "Assistant")
        await self.wait("Подтверждение")
        other = Core(self.path, None, self.m)
        self.assertEqual(other.r["state"], "Подтверждение")
        await other.control("approve", other.r["id"])
        await other.job
        self.assertEqual(other.r["state"], "Готово")
        self.assertEqual(len(self.m.prompts), 5)
        self.c.r = other.r
        other.close()

    async def test_independent_questions(self):
        self.c.start("Сделай", "Autopilot")
        await self.c.job
        first = self.c.r["id"]
        self.c.start("Создай сайт", "Swarm")
        await self.c.job
        second = self.c.r["id"]
        self.assertEqual(len(self.c.waiting()), 2)
        self.c.start("Текст", "Autopilot")
        active = self.c.r["id"]
        await self.c.control("reply", first, "Напиши поздравление")
        with self.assertRaises(ValueError):
            await self.c.control("reply", first, "Повтор")
        await self.c.control("stop", second)
        self.assertEqual(self.c.r["id"], active)
        self.assertEqual(self.c.waiting()[0]["state"], "В очереди")
        await self.c.job
        self.c.dispatch()
        await self.c.job
        self.assertEqual(self.c.r["id"], first)
        self.assertEqual(self.c.r["state"], "Готово")
        self.assertEqual(self.c.waiting(), [])
        self.assertEqual(self.c.history()[1]["state"], "Остановлено")

    async def test_project_questions_long_branch(self):
        questions = iter(["Где проходит встреча?", "Кто читатель?"])

        async def asking(system, prompt, shape, limit, update):
            if shape == PLAN:
                question = next(questions, None)
                if question:
                    return {
                        "task1": "ВОПРОС: " + question,
                        "task2": "",
                        "role1": "Автор",
                        "role2": "Редактор",
                    }
            return await self.m(system, prompt, shape, limit, update)

        self.c.model = asking
        original = "Напиши приглашение " + "а" * 4020 + " КОНЕЦ_ТЗ"
        self.c.start(original, "Autopilot")
        await self.c.job
        key = self.c.r["id"]
        with self.assertRaises(ValueError):
            await self.control("reply", "я" * 4097)
        await self.control("reply", "У старого маяка на восточном берегу в восемь утра")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Вопрос")
        self.c.close()
        self.c = Core(self.path, None, asking)
        await self.c.control("reply", key, "Учителя начальной школы")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Готово")
        self.assertGreater(len(self.c.r["task"]), 4096)
        self.c.revise(key, "Отдельная концовка")
        await self.c.job
        self.m.prompts.clear()
        self.c.revise(self.c.r["id"], "Без эмодзи")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Готово")
        self.assertGreaterEqual(len(self.m.prompts), 5)
        for prompt in self.m.prompts:
            for marker in [
                "КОНЕЦ_ТЗ",
                "Где проходит встреча?",
                "У старого маяка",
                "Кто читатель?",
                "Учителя начальной школы",
                "Отдельная концовка",
                "Без эмодзи",
            ]:
                self.assertEqual(prompt.count(marker), 1, marker)
        self.c.revise(key, "Другая концовка")
        await self.c.job
        self.assertNotIn("Отдельная концовка", self.m.prompts[-1])
        self.assertIn("Другая концовка", self.m.prompts[-1])

    async def test_retry_does_not_duplicate_answers(self):
        self.m.fail = 2
        self.c.start("Сделай", "Autopilot")
        await self.c.job
        await self.control("reply", "Напиши поздравление для Анны")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Нужна доработка")
        self.c.retry(self.c.r["id"])
        await self.c.job
        self.assertEqual(self.c.r["state"], "Готово")
        self.assertEqual(self.m.prompts[-1].count("для Анны"), 1)
        self.assertEqual(self.m.prompts[-1].count("Какая тема"), 1)

    async def test_recover_complete_text_after_rejection(self):
        self.c.start("Напиши текст о маяке", "Autopilot")
        await self.c.job
        source = "Вступление " + "м" * 1800 + " ФИНАЛ_ИСХОДНИКА"
        self.c.r["result"] = source
        self.c.event(0, "Сохранён полный текст")
        self.m.fail = self.m.reviews + 2
        self.c.revise(self.c.r["id"], "Сделай строже")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Нужна доработка")
        self.c.revise(self.c.r["id"], "Сохрани последнюю строку")
        await self.c.job
        self.assertIn(source, self.m.prompts[-1])
        self.assertIn("Сделай строже", self.m.prompts[-1])
        self.assertIn("Сохрани последнюю строку", self.m.prompts[-1])

    async def test_long_revision(self):
        original = "Проект " + "а" * 1700 + " сохранить финал"
        self.c.start(original, "Autopilot")
        await self.c.job
        self.c.revise(self.c.r["id"], "Уточни заголовок")
        self.assertTrue(self.c.r["task"].startswith(original))
        await self.c.job
        self.assertIn("сохранить финал", self.m.prompts[-1])

    async def test_recover_interrupted(self):
        self.c.start("Напиши текст о маяке", "Assistant", note_id="n1")
        key = self.c.r["id"]
        await self.c.shutdown()
        self.assertEqual(self.c.r["state"], "Прервано")
        self.c.close()
        self.c = Core(self.path, None, self.m)
        self.c.dispatch()
        self.assertIsNone(self.c.job)
        self.c.retry(key)
        await self.c.job
        self.assertEqual(self.c.r["retry_of"], key)
        self.assertEqual(self.c.r["note_id"], "n1")
        self.assertEqual(self.c.r["state"], "Подтверждение")
        with self.assertRaises(ValueError):
            self.c.retry(key)
        await self.control("stop")
        stopped = self.c.r["id"]
        with self.assertRaises(ValueError):
            self.c.retry(stopped)
        self.assertEqual(len(self.c.history()), 2)

    async def test_shutdown_while_working(self):
        self.m.delay = 0.5
        self.c.start("Напиши текст о маяке", "Swarm")
        await asyncio.sleep(0.02)
        await self.c.shutdown()
        self.assertEqual(self.c.r["state"], "Прервано")
        self.assertFalse(self.c.calls)

    async def test_office(self):
        path = self.path.with_suffix(".office")
        db = sqlite3.connect(path)
        db.executescript(
            "create table jobs(id,body,state); insert into jobs values (1,'текст','готово');"
        )
        db.close()
        before = path.read_bytes()
        self.assertEqual(office_tasks(path)[0]["task"], "текст")
        self.assertEqual(before, path.read_bytes())
        self.assertTrue(invalid("Составь 3 пункта", "один"))
        self.assertTrue(
            schedule_error("Объявление в субботу в 12:00", "В среду в 12:00")
        )
        self.assertTrue(schedule_error("Анонс в 12:00", "В 15:00"))
        self.assertFalse(schedule_error("Анонс в субботу", "Суббота"))

    async def test_api(self):
        headers = {"Host": HOST, "Origin": "http://" + HOST}
        async with TestClient(TestServer(build(self.c))) as client:
            self.assertEqual((await client.get("/history")).status, 403)
            self.assertEqual(
                (
                    await client.post(
                        "/command",
                        json={},
                        headers={**headers, "Origin": "http://example.org"},
                    )
                ).status,
                403,
            )
            self.assertEqual((await client.get("/", headers=headers)).status, 200)
            ws = await client.ws_connect("/live", headers=headers)
            self.assertIn("cpu", (await ws.receive_json())["stats"])
            self.assertEqual(
                (
                    await client.post(
                        "/command",
                        json={"action": "start", "task": "", "mode": "Swarm"},
                        headers=headers,
                    )
                ).status,
                400,
            )
            res = await client.post(
                "/command",
                json={"action": "start", "task": "Текст", "mode": "Assistant"},
                headers=headers,
            )
            self.assertEqual(res.status, 200)
            self.assertEqual((await ws.receive_json())["run"]["state"], "Подтверждение")
            await ws.close()
            self.assertEqual(
                (await (await client.get("/history", headers=headers)).json())[0]["id"],
                (await res.json())["id"],
            )

    async def test_bridge(self):
        log = self.path.with_name("agent-events.jsonl")
        other = Core(":memory:", log, self.m)
        other.start("Секретный текст", "Swarm")
        await other.job
        other.close()
        lines = log.read_text()
        self.assertNotIn("Секретный", lines)
        self.assertTrue(all(json.loads(line)["lumio_agent"]=="Lumo Live" for line in lines.splitlines()))
        events = [json.loads(line)["hook_event_name"] for line in lines.splitlines()]
        self.assertEqual(events.count("SubagentStart"), 3)
        self.assertEqual(events.count("SubagentStop"), 3)
        self.assertEqual(events[-2:], ["Stop", "SessionEnd"])


class Integration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.c = Core(self.root / "lumo.sqlite", None, Model())

    async def asyncTearDown(self):
        if self.c.occupied():
            await self.c.control("stop", self.c.r["id"])
        self.c.close()
        self.temp.cleanup()

    async def test_thought_once(self):
        import intake_live
        from inbox import poll

        old = self.root / "office.sqlite"
        db = sqlite3.connect(old)
        db.executescript("""create table jobs(id primary key,src,body,state);
        create table office(id primary key,fp,kind,owner,result,stamp);
        insert into jobs values('note','2026-12-24.md','Люмо: Assistant: Напиши аннотацию','новая');""")
        with patch.object(intake_live, "APP", self.root):
            self.assertTrue(
                intake_live.route(
                    db, "note", "Люмо: Assistant: Напиши аннотацию", "abc", "now"
                )
            )
        self.assertFalse(intake_live.accepts("Идея на завтра", "2026-12-24.md"))
        self.assertFalse(intake_live.accepts("Создай сайт", "прямая задача"))
        poll(self.c, old)
        self.assertEqual(self.c.r["task"], "Напиши аннотацию")
        self.assertEqual(self.c.r["mode"], "Assistant")
        await asyncio.sleep(0.035)
        await self.c.control("approve", self.c.r["id"])
        await self.c.job
        poll(self.c, old)
        self.assertEqual(len(self.c.history()), 1)
        with patch.object(intake_live, "LIVE", self.root):
            results = []
            intake_live.sync(db, lambda *args: results.append(args), None, self.root)
            self.assertIn(self.c.r["artifact"], results[0][4])
        db.close()

    async def test_skills(self):
        from skills import PROFILES, guide, profile

        self.assertGreaterEqual(len(PROFILES), 28)
        for role in PROFILES:
            self.assertTrue(profile(role)["available"], role)
            self.assertLessEqual(len(guide(role)), 580)
        with patch("core.metrics", return_value={"parallel": True}):
            self.c.start(
                "Составь короткую инструкцию о подготовке презентации.", "Swarm"
            )
            await self.c.job
            self.assertEqual(len(self.c.r["agents"]), 6)
            self.assertEqual(self.c.r["done"], 7)
            self.assertTrue(all(a.get("skill") for a in self.c.r["agents"]))

    async def test_aquarium(self):
        async def local(system, prompt, shape, limit, update):
            if not shape:
                return "Браузер проверил сайт"
            return {
                k: v.get("enum", ["Создай сайт за 10 минут"])[0]
                for k, v in shape["properties"].items()
            }

        self.c.model = local
        self.c.start("Создай сайт с аквариумом и 9 рыбками", "Swarm")
        await self.c.job
        r = self.c.r
        self.assertEqual(r["state"], "Готово", r["events"][-3:])
        self.assertEqual(len(r["agents"]), 7)
        self.assertEqual(r["done"], 7)
        data = (self.c.output / r["artifact"]).read_text()
        self.assertIn("length:9}", data)
        self.assertNotIn("10 минут", data)
        self.assertTrue((self.c.output / (r["id"] + "-mobile.jpg")).exists())

        key = r["id"]
        self.c.revise(key, "Сделай 12 рыбок")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Готово", self.c.r["events"][-3:])
        self.assertEqual(self.c.r["project"], {**r["project"], "count": "12"})
        self.assertIn("length:12}", (self.c.output / self.c.r["artifact"]).read_text())
        self.assertEqual(data, (self.c.output / r["artifact"]).read_text())
        with self.assertRaises(ValueError):
            self.c.revise(key, "", {"count": "70"})
        (self.c.output / r["artifact"]).write_text("Пользовательская версия")
        with self.assertRaisesRegex(ValueError, "изменён"):
            self.c.revise(key, "", {"count": "5"})

    async def test_project(self):
        from projects import render
        from studio import kind

        for request, expected in [
            ("Хочу сайт о видеомонтаже", "site"),
            ("Создай сайт о видео", "site"),
            ("Создай сайт магазина аквариумов", "site"),
            ("Напиши текст для сайта о бирже", "text"),
            ("Расскажи о бирже", "text"),
            ("Хочу торговать на бирже", "paper"),
        ]:
            self.assertEqual(kind(request), expected)

        async def local(system, prompt, shape, limit, update):
            if not shape:
                return "Проверка Chrome"
            return {
                k: v.get("enum", [k + " готово"])[0]
                for k, v in shape["properties"].items()
            }

        self.c.model = local
        self.c.start("Создай сайт о цветах", "Assistant")
        await self.c.job
        await self.c.control("approve", self.c.r["id"])
        await self.c.job
        old = self.c.r
        self.assertEqual(old["state"], "Макет готов", old["events"][-3:])
        self.assertEqual(old["done"], 9)
        text = "<script>alert(1)</script>"
        self.c.revise(old["id"], "", {"title": text, "theme": "ночь"})
        await self.c.job
        self.assertEqual(self.c.r["state"], "Подтверждение")
        self.assertIn(text, " ".join(self.c.r["plan"]))
        await self.c.control("approve", self.c.r["id"])
        await self.c.job
        r = self.c.r
        self.assertEqual(r["state"], "Макет готов", r["events"][-3:])
        self.assertEqual(
            r["project"], {**old["project"], "title": text, "theme": "ночь"}
        )
        source = (self.c.output / r["artifact"]).read_text()
        self.assertNotIn("<script>", source)
        self.assertIn("&lt;script&gt;", source)
        self.assertEqual(source, render("site", r["project"]))
        with self.assertRaises(ValueError):
            self.c.revise(r["id"], "", {"custom": "!"})
        with self.assertRaises(ValueError):
            self.c.revise(r["id"], "", {"theme": "ночь"})

        self.c.revise(r["id"], "Добавь кнопку оплаты")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Нужна доработка")
        self.assertNotIn("artifact", self.c.r)
        failed_id = self.c.r["id"]
        with self.assertRaisesRegex(ValueError, "не совпадает"):
            self.c.revise(
                failed_id, "", {"title": "Вторая попытка"}, expected_base=failed_id
            )
        self.c.revise(failed_id, "", {"title": "Вторая попытка"}, expected_base=r["id"])
        self.assertEqual(self.c.r["base_id"], r["id"])
        await self.c.job
        self.assertEqual(self.c.r["parent"], failed_id)
        self.assertEqual(list(self.c.lineage(failed_id))[1]["id"], r["id"])
        self.assertIn("Добавь кнопку оплаты", self.c.project_brief())
        self.assertEqual(self.c.r["state"], "Подтверждение")
        await self.c.control("stop", self.c.r["id"])

    async def test_version_branch(self):
        from projects import digest

        folder = self.c.output
        folder.mkdir(exist_ok=True)
        with self.c.db:
            for n in range(46):
                key = f"{n:032x}"
                row = {
                    "id": key,
                    "stamp": n,
                    "state": "Готово",
                    "kind": "text",
                    "result": str(n),
                    "artifact": key + ".html",
                    "source_hash": digest(str(n)),
                }
                (folder / row["artifact"]).write_text(str(n))
                if n == 0:
                    del row["kind"], row["artifact"], row["source_hash"]
                    row.update(
                        task="Исходный текст\nУточнение: Маяк",
                        answers=[["Где?", "Маяк"]],
                    )
                if n == 44:
                    row.update(
                        task="Новое задание",
                        replaced_brief=True,
                        answers=[["Что?", "Статья"]],
                    )
                    row["parent"] = "0" * 32
                if n == 45:
                    row["answers"] = [["Что?", "Статья"], ["Как?", "Кратко"]]
                    row["retry_of"] = f"{44:032x}"
                self.c.db.execute(
                    "insert into runs values(?,?,?)", (key, n, json.dumps(row))
                )
        (folder / (f"{44:032x}.html")).write_text("Отредактирован")
        async with TestClient(TestServer(build(self.c))) as client:
            response = await client.get("/versions/" + key, headers={"Host": HOST})
            items = await response.json()
            self.assertEqual([x["stamp"] for x in items], [45, 44, 0])
            self.assertEqual(items[2]["step"]["text"], "Исходный текст")
            self.assertEqual(items[2]["step"]["answers"], [["Где?", "Маяк"]])
            self.assertIn("вместо", items[1]["step"]["label"])
            self.assertEqual(items[0]["step"]["answers"], [["Как?", "Кратко"]])
            self.assertTrue(items[1]["unavailable"])
            self.assertIsNone(items[1]["artifact"])
            self.assertEqual(items[2]["result"], "0")
            self.assertNotIn("task", items[0])
            self.assertEqual(
                (await client.get("/versions/unknown", headers={"Host": HOST})).status,
                404,
            )
            self.assertEqual((await client.get("/versions/" + key)).status, 403)

    async def test_safe_html(self):
        from studio import document

        self.assertNotIn(
            "<script>", document("<script>", "<script>", "лес", "<script>")
        )
        self.c.start("Тест", "Autopilot")
        await self.c.job
        async with TestClient(TestServer(build(self.c))) as client:
            for name, status in [
                (self.c.r["artifact"], 200),
                ("server.py", 404),
                ("a" * 32 + ".html", 404),
            ]:
                res = await client.get("/result/" + name, headers={"Host": HOST})
                self.assertEqual(res.status, status)

    async def test_reply_and_revision(self):
        self.c.start("Создай сайт", "Swarm")
        await asyncio.sleep(0.02)
        self.assertEqual(self.c.r["state"], "Вопрос")
        key = self.c.r["id"]
        await self.c.control("reply", key, "О путешествиях")
        await self.c.control("stop", key)
        self.c.revise(key, "Добавь цены")
        self.assertEqual(self.c.r["parent"], key)
        self.assertIn("путешествиях", self.c.r["task"])
        await self.c.control("stop", self.c.r["id"])

    async def test_birds_and_exchange(self):
        for task, state in [
            ("Создай кормушку для птиц в браузере в виде сайта", "Готово"),
            ("Хочу торговать на бирже", "Тренажёр готов"),
        ]:
            self.c.start(task, "Swarm")
            await self.c.job
            self.assertEqual(self.c.r["state"], state, self.c.r["events"][-3:])
            self.assertTrue((self.c.output / self.c.r["artifact"]).exists())

    async def test_pairs_and_choice(self):
        from studio import kind

        self.assertEqual(kind("Создай змейку"), "game_request")
        self.assertEqual(kind("Напиши текст про игру на память"), "text")
        self.assertEqual(kind("Сделай игру\nУточнение: описание"), "text")
        self.c.start("Сделай игру", "Assistant")
        await self.c.job
        key = self.c.r["id"]
        self.assertEqual(self.c.r["state"], "Вопрос")
        await self.c.control("reply", key, "Найди пару, 7 пар")
        await self.c.job
        self.assertIn("8 пар", self.c.r["question"])
        await self.c.control("reply", key, "4 пары")
        await self.c.job
        self.assertEqual(self.c.r["state"], "Подтверждение")
        await self.c.control("approve", key)
        await self.c.job
        r = self.c.r
        self.assertEqual(r["state"], "Прототип игры", r["events"][-3:])
        self.assertEqual(r["project"]["pairs"], "4")
        self.assertEqual(r["done"], 5)
        self.assertTrue((self.c.output / r["artifact"]).is_file())
        self.c.revise(key, "", {"pairs": "8", "title": "Двойники"})
        await self.c.job
        await self.c.control("approve", self.c.r["id"])
        await self.c.job
        self.assertEqual(self.c.r["state"], "Прототип игры", self.c.r["events"][-3:])
        self.assertEqual(self.c.r["project"]["pairs"], "8")
        self.assertEqual(self.c.r["parent"], key)

    async def test_unclaimed_thought_retry(self):
        import fcntl
        from unittest.mock import Mock

        import intake_live as adapter

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""create table jobs(id,state);
        create table office(id,result,kind);
        insert into jobs values('one','Lumo Live'),('two','Lumo Live'),('three','Остановлено');
        insert into office values('one','','LIVE'),('two','','LIVE'),('three','','LIVE');""")
        live = self.root / "mock"
        live.mkdir()
        update = Mock()
        render = Mock()
        with (
            patch.object(adapter, "LIVE", live),
            patch.object(adapter, "seen", {}),
            patch.object(adapter, "time") as clock,
            patch.object(adapter.subprocess, "run") as launch,
        ):

            def at(t):
                clock.monotonic.return_value = t
                adapter.sync(db, update, render, live)

            launch.side_effect = OSError("test")
            at(0)
            at(10)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(update.call_count, 2)
            launch.side_effect = None
            with (live / "service.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                at(80)
                self.assertEqual(launch.call_count, 1)
            at(156)
            at(307)
            at(608)
            at(1000)
            self.assertEqual(launch.call_count, 3)
            self.assertEqual(set(adapter.seen), {"one", "two"})
            self.assertIn("вручную", update.call_args.args[4])
            db.execute("UPDATE jobs SET state='Остановлено'")
            at(1500)
            self.assertEqual(adapter.seen, {})
            self.assertEqual(launch.call_count, 3)

    async def test_video(self):
        async def local(system, prompt, shape, limit, update):
            if shape:
                return {
                    "first": "Первый кадр",
                    "second": "Второй кадр",
                    "last": "Финал",
                }
            return "Идея"

        self.c.model = local
        self.c.start("Создай видео о лесе", "Swarm")
        await self.c.job
        self.assertEqual(self.c.r["state"], "На проверке", self.c.r["events"][-3:])
        self.assertFalse(self.c.r["supervision"]["accepted"])
        self.assertTrue(self.c.r["artifact"].endswith(".mp4"))
