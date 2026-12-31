import unittest
from unittest.mock import patch
from core import Core
from routing import preview


class Draft(unittest.TestCase):
    def setUp(self):
        self.core = Core(":memory:", None, model=None, interactive_offers=True)
        self.addCleanup(self.core.close)

    def plan(self, task, mode="Swarm", roles=(), quota=None):
        return preview(self.core, task, mode, roles, quota=quota)["checks"]

    def test_is_read_only(self):
        before = self.core.db.total_changes
        with patch("subprocess.Popen", side_effect=AssertionError), patch("socket.socket.connect", side_effect=AssertionError):
            for task in (
                "Создай сайт из моих уроков",
                "Сделай смету: Кисти 90; Краска 170",
                "Сними видеообзор проекта «Тихий сад»",
                "@«Гравировщик», напиши три совета",
                "Создай сайт из моего текста",
                "Создай приложение для сада",
                "Сделай ролик о попугаях с озвучкой",
            ):
                self.plan(task)
        self.assertEqual(self.core.db.total_changes, before)
        self.assertEqual(len(self.core.office.entries), 48)
        self.assertIsNone(self.core.job)
        self.assertFalse(self.core.history())
        self.assertFalse(list(self.core.output.iterdir()))

    def test_approval_and_limits(self):
        cold = self.plan("Сделай сайт с регистрацией и фильтрами")
        self.assertTrue(cold["codex"] and cold["confirm"])
        self.assertIn("ZIP с исходниками", cold["files"])
        self.assertIn("Свежих лимитов нет", " ".join(cold["notes"]))
        limited = self.plan("Codex: сделай трекер", quota={
            "checked":12000000, "allowed":True, "primary":[79,0], "secondary":[2,0]})
        self.assertTrue(limited["paused"] and limited["codex"])
        self.assertFalse(limited["confirm"])
        self.assertTrue(self.plan("Codex: сделай трекер", "Assistant")["confirm"])
        self.assertFalse(self.plan("Открой проект «Тихий сад»")["codex"])
        self.assertFalse(self.plan("Сделай сайт с регистрацией",roles=["Дизайнер"])["codex"])

    def test_questions_and_files(self):
        self.assertIn("цен",self.plan("Сделай смету")["question"])
        self.assertIn("строк",self.plan("Сделай смету: Ткань 4; Краска")["question"])
        ledger=self.plan("Сделай смету: Ткань 4; Краска 450")
        self.assertIn("XLSX",ledger["files"])
        self.assertFalse(ledger["question"])
        self.assertFalse(self.plan("Создай сайт из моего текста: # Парк\nСад\n## Вход\nВ 10:00".replace("\\n","\n"))["question"])
        self.assertTrue(self.plan("Сделай видео о закате, 12 сцен")["question"])
        self.assertIn("игр",self.plan("Создай игру")["question"])
        self.assertIn("Уточните",self.plan("Сделай сайт")["question"])
        self.assertTrue(self.plan("@КтоЭтот, сделай сайт")["question"])
        self.assertFalse(self.plan("Найди свежие новости в интернете")["files"])
        self.assertEqual(self.plan("Сделай сайт про сад")["files"],["HTML"])

    def test_missing_tools_are_specific(self):
        with patch("readiness.executable",return_value=False):
            video=self.plan("@Говорун, сделай видео про рассвет")
            self.assertEqual(video["missing"],["FFmpeg","Синтез речи macOS"])
            self.assertEqual(self.plan("Сделай видео без звука про лес")["missing"],["FFmpeg"])
            self.assertIn("Chrome", self.plan("Сделай сайт про лес")["missing"])
            self.assertNotIn("Chrome",self.plan("Напиши текст о соснах")["missing"])
            self.assertIn("Клиент Codex",self.plan("Создай приложение для школы")["missing"])

    def test_direct_voice_scenes(self):
        task = "@Говорун, сделай ролик о птицах, 2 сцены\nСцена 1 — Утро в лесу\nСцена 2 — Дятел на сосне"
        plan=preview(self.core,task,"Swarm",[])
        self.assertNotIn("Орнитолог",[p["role"] for p in plan["people"]])
        self.assertIn("Диктор",[p["role"] for p in plan["people"]])
        self.assertFalse(plan["checks"]["question"])
        self.assertNotIn("Qwen", str(plan["checks"]))

    def test_scoped_work(self):
        raw = "@Компас и @Копейкин, отметьте точки на карте; оцените бюджет поездки"
        people = preview(self.core, raw, "Swarm", [])["people"]
        tasks = {p["role"]: p["focus"] for p in people if p.get("focus")}
        self.assertEqual(tasks, {"Картограф": "отметьте точки на карте",
                                 "Финансовый аналитик": "оцените бюджет поездки"})
        for task in ["Напиши статью «карта; бюджет поездки»", "Карта и бюджет",
                     "Нужны идеи; проясни детали", "Карта и бюджет; цена и точки"]:
            self.assertFalse(self.core.office.assignments(task,list(tasks)),task)


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def test_exact_delivery(self):
        from core import REVIEW
        prompts={}
        async def local(system,prompt,shape,limit,update):
            if shape == REVIEW:
                return dict(verdict="PASS",reason="Проверено")
            if "Твоя часть:" in prompt:
                prompts["Ты "+system.rsplit("Ты ",1)[1].split(".")[0]] = prompt.split("Твоя часть:")[-1]
            return "Порядок остановок и стоимость билета"
        c=Core(":memory:",None,local)
        try:
            c.start("@Компас и @Копейкин, отметьте точки на карте; оцените бюджет поездки","Swarm")
            await c.job
            self.assertEqual(c.r["state"],"Готово")
            self.assertEqual(len(prompts),2,prompts)
            self.assertIn("точки на карте",prompts["Ты Картограф"])
            self.assertIn("бюджет поездки",prompts["Ты Финансовый аналитик"])
            self.assertNotIn("точки на карте",prompts["Ты Финансовый аналитик"])
            self.assertNotIn("расстояния", prompts["Ты Картограф"])
            self.assertEqual(c.r["agents"][1]["focus"],"отметьте точки на карте")
        finally:
            c.close()
