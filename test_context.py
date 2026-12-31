import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import ContextOverflow, Core, generate, model_error

OVERFLOW = "request (24009 tokens) exceeds the available context size (8192 tokens)"


class Response:
    status = 200

    def __init__(self, *chunks):
        self.chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    @property
    def content(self):
        async def lines():
            for chunk in self.chunks:
                yield b"data: " + json.dumps(chunk).encode() + b"\n"

        return lines()


class ContextTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_error(self):
        partial = {"model": "qwen3-4b", "choices": [{"delta": {"content": "Часть"}}]}
        for event, exception, detail in [
            (
                {"error": {"message": OVERFLOW + " секрет"}},
                ContextOverflow,
                "24009.*8192",
            ),
            ({"error": {"message": "секрет"}}, ValueError, "прервала"),
            (
                {
                    "model": "qwen3-4b",
                    "choices": [{"finish_reason": "length", "delta": {}}],
                },
                ValueError,
                "лимита ответа",
            ),
        ]:
            with patch(
                "aiohttp.ClientSession.post", return_value=Response(partial, event)
            ):
                with self.assertRaisesRegex(exception, detail) as raised:
                    await generate("test", "test", None, 20, lambda _: None)
                self.assertNotIn("секрет", str(raised.exception))
        self.assertIsInstance(
            model_error("context_length_exceeded", 400), ContextOverflow
        )
        self.assertEqual(str(model_error("секрет", 500)), "LM Studio HTTP 500")

    def test_exact_history_references(self):
        value = "Большой фрагмент " * 70
        old = "Старый фрагмент " * 70
        with tempfile.TemporaryDirectory() as d:
            c = Core(Path(d) / "db", None)
            try:
                c.r = {"parent": "last"}
                c.lineage = lambda _: iter(
                    [
                        {"task": "Сайт", "changes": {"body1": value, "title": "Новое"}},
                        {"task": "Сайт", "changes": {"body1": old}},
                        {"task": "Сайт", "answers": [["Что сохранить?", "Контакты"]]},
                    ]
                )
                full = c.project_brief()
                compact = c.project_brief(current_fields={"body1": value})
                self.assertIn(value, full)
                self.assertNotIn(value, compact)
                self.assertIn("текущей версии: body1", compact)
                for marker in (old, "Новое", "Контакты", "Что сохранить?"):
                    self.assertIn(marker, compact)
                self.assertEqual(full, c.project_brief(current_fields={"body2": value}))
                self.assertEqual(full, c.project_brief())
            finally:
                c.close()

    async def test_recover_branch(self):
        async def model(system, prompt, shape, limit, update):
            if "Запрошенная правка:" in prompt:
                raise ContextOverflow("Не помещается")
            return {
                k: v.get("enum", [k + " готово"])[0]
                for k, v in shape["properties"].items()
            }

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "db"
            c = Core(path, None, model)
            try:
                c.start("Создай сайт о саде с двумя разделами", "Swarm")
                await c.job
                root = c.r
                old = (c.output / root["artifact"]).read_bytes()
                c.revise(root["id"], "Сделай описание живее")
                await c.job
                failed = c.r
                self.assertEqual(failed["state"], "Нужна доработка")
                self.assertIn("Поля проекта", failed["result"])
                self.assertNotIn("artifact", failed)
                c.close()
                c = Core(path, None, model)
                c.revise(
                    failed["id"],
                    "",
                    {"lead": "В саду цветут розы."},
                    expected_base=root["id"],
                )
                await c.job
                self.assertEqual(c.r["project"]["lead"], "В саду цветут розы.")
                self.assertEqual((c.output / root["artifact"]).read_bytes(), old)
                self.assertIn("Сделай описание живее", c.project_brief())
                self.assertEqual(
                    [v["id"] for v in c.lineage(c.r["id"])],
                    [c.r["id"], failed["id"], root["id"]],
                )
            finally:
                c.close()
