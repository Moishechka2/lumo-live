"""Private appointments, restarts and native-window commands on isolated jobs."""

import asyncio
import json
import os
import sys
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from core import Core
from server import HOST, build
from test_lumo import Model
from worker_process import run_worker


class Workstation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = Model()
        self.c = Core(":memory:", None, self.model)
        self.client = TestClient(TestServer(build(self.c)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers = {"Host": HOST, "Origin": "http://" + HOST}

    async def pulse(self):
        async with self.client.get("/island", headers=self.headers) as res:
            self.assertEqual(res.status, 200)
            return await res.json()

    async def monitor(self, key, slot, role, status=200):
        async with self.client.get(f"/workstation/{key}/{slot}", params={"role": role},
                                   headers=self.headers) as res:
            self.assertEqual(res.status, status)
            return await res.json()

    async def send(self, data, status=200):
        async with self.client.post("/command", json=data, headers=self.headers) as res:
            val = await res.json()
            self.assertEqual(res.status, status, val)
            return val

    async def active(self):
        self.model.worker_gate = asyncio.Event()
        self.c.start("@Компас и @Копейкин, отметьте точки на карте; оцените бюджет поездки", "Swarm")
        async with asyncio.timeout(2):
            while not self.model.active:
                await asyncio.sleep(.005)
        return self.c.r["id"]

    async def test_pause_resume_ticket_and_pinned_seat(self):
        key = await self.active()
        self.c.enqueue("Сделай", "Autopilot")
        pulse = await self.pulse()
        self.assertEqual((pulse["pending"], pulse["queued"]), (1, 1))
        self.assertEqual(pulse["links"][0]["role"], "Картограф")
        info = await self.monitor(key, "1", "Картограф")
        self.assertTrue(info["active"] and info["current"])
        self.assertIn("карте", info["assignment"])
        await self.monitor(key, "1", "Проверяющий", 400)
        await self.monitor(key, "-1", "Картограф", 400)
        first = dict(action="pause", id=key, control=pulse["control"])
        await self.send({**first, "slot": "1", "role": "Автор"}, 400)
        await self.send(first)
        self.assertFalse(self.c.calls)
        paused = await self.pulse()
        self.assertFalse(paused["releasing"])
        self.assertEqual(paused["state"], "Пауза")
        again = dict(action="resume", id=key, control=paused["control"])
        await self.send(again)
        await self.send(first, 400)
        await self.send({**first, "control": (await self.pulse())["control"]})
        await self.send(again, 400)
        self.assertEqual(self.c.r["state"], "Пауза")
        await self.send(dict(action="stop", id=key, control=(await self.pulse())["control"]))
        self.c.dispatch()
        await self.c.job
        self.assertNotEqual(key, self.c.r["id"])
        old = await self.monitor(key, "1", "Картограф")
        self.assertFalse(old["current"])
        self.assertEqual(old["state"], "Остановлено")
        await self.send(first, 400)

    async def test_single_question_once_while_other_project_runs(self):
        self.c.start("Сделай", "Swarm")
        await self.c.job
        key = self.c.r["id"]
        live = await self.active()
        old = await self.monitor(key, "0", "Координатор")
        reply = dict(action="reply_desk", id=key, slot="0", role="Координатор",
                     note="Рассказ про маяк", question=old["question"]["token"])
        self.assertFalse(old["current"])
        await self.send({**reply, "question": "event-0"}, 400)
        await self.send(reply)
        await self.send(reply, 400)
        self.assertEqual(self.c.r["id"], live)
        after = await self.pulse()
        self.assertEqual(after["pending"] - after["queued"], 0)
        self.assertEqual(after["queued"], 1)

    async def test_parallel_questions_reverse_and_stale_answers(self):
        async def need_info(system, *args):
            return "ВОПРОС: Сколько точек?" if "Картограф" in system else "ВОПРОС: Какая валюта?"

        self.c.model = need_info
        self.c.start("@Компас и @Копейкин, отметьте точки на карте; оцените бюджет поездки", "Swarm")
        await self.c.job
        key = self.c.r["id"]
        self.assertEqual((await self.pulse())["pending"], 2)
        info = [await self.monitor(key, str(i), self.c.r["agents"][i]["role"]) for i in [2, 1]]
        self.c.model = self.model
        await self.active()
        for item, note in zip(info, ["Рубли", "Три"]):
            body = dict(action="reply_desk", id=key, slot=str(item["slot"]), role=item["role"],
                        note=note, question=item["question"]["token"])
            await self.send(body)
            await self.send(body, 400)
        row = next(self.c.lineage(key))
        self.assertEqual(row["respondents"], ["Финансовый аналитик", "Картограф"])
        self.assertEqual([x[-1] for x in row["answers"]], ["Рубли", "Три"])

    async def test_legacy_question_matched_only_by_its_event(self):
        self.c.start("Сделай", "Swarm")
        await self.c.job
        r = self.c.r
        r.pop("asked_by")
        r.pop("question_id")
        r["agents"][0].update(text="", status="Ожидание")
        self.c.event(1, "Уточнение сохранено")
        before = self.c.db.total_changes
        pulse = await self.pulse()
        self.assertEqual([(v["role"], v["slot"]) for v in pulse["links"]], [("Координатор",0)])
        desk = await self.monitor(r["id"], "0", "Координатор")
        self.assertEqual(desk["question"]["text"], r["question"])
        self.assertEqual(desk["question"]["token"], self.c.waiting()[0]["question_id"])
        self.assertIn(r["id"],desk["question"]["token"])
        self.assertEqual(desk["status"], "Вопрос")
        self.assertEqual(self.c.db.total_changes, before)
        r["question"] = "Нет соответствующего события"
        self.c.event(0, "Проверка")
        self.assertEqual((await self.pulse())["links"], [])

    async def test_pinned_frame_ignores_other_versions(self):
        key = await self.active()
        a = self.c.r["agents"][1]
        a["role"] = "Браузер"
        self.c.r["frames"] = [
            {"image": "0"*32+"-view-8.jpg", "label": "другая версия"},
            {"image": key+"-view-9.jpg", "label": "проверка", "click": [.2, .5]},
        ]
        desk = await self.monitor(key, "1", "Браузер")
        self.assertEqual([v["image"] for v in desk["frames"]], [key+"-view-9.jpg"])
        self.assertNotIn("checkpoint", desk)

    async def test_change_during_pause_blocks_resume(self):
        key = await self.active()
        await self.c.control("pause", key)
        saved = next(self.c.lineage(key))
        with self.c.db:
            self.c.db.execute("UPDATE runs SET body=? WHERE id=?",
                              (json.dumps(dict(saved, task="Другое задание")), key))
        with self.assertRaisesRegex(ValueError, "Изменились"):
            await self.c.control("resume", key)
        self.assertEqual(self.c.r["state"], "Пауза")
        self.assertFalse(self.model.active)

    async def test_movie_rechecks_source_before_restart(self):
        import hashlib
        key = await self.active()
        self.c.r.update(film_base="sample-garden", film_input=hashlib.sha256(b"page").hexdigest())
        await self.c.control("pause", key)
        with patch("screen_movie.source", return_value=("sample-garden", "", "", b"changed", [])):
            with self.assertRaisesRegex(ValueError, "Изменилась страница"):
                await self.c.control("resume", key)
        self.assertEqual(self.c.r["state"], "Пауза")

    async def test_pause_owns_process_group(self):
        pid = asyncio.Future()
        async def process():
            return await run_worker(sys.executable, "-u", "-c",
                                    "import os,time; print(os.getpid()); time.sleep(20)",
                                    on_step=lambda line: pid.set_result(int(line)))
        async def trial():
            await self.c.call(0, "Инструмент", None, None, tool=process)
        with patch.object(self.c, "pipeline", trial):
            self.c.start("Тест остановки", "Swarm")
            worker = await asyncio.wait_for(pid, 4)
            await self.c.control("pause", self.c.r["id"])
            self.assertFalse(self.c.calls)
            with self.assertRaises(ProcessLookupError):
                os.kill(worker, 0)
