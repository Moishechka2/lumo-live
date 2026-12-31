"""Small, local-only LM Studio model pool. Never evict another application's model."""

import asyncio
import time
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import aiohttp
import psutil

from worker_process import run_worker

PRIMARY = "qwen3-4b"
LIGHT = "qwen3-1.7b"
ALIAS = "lumio-qwen-small"
NEMO = "nvidia-nemotron-3-nano-4b"
VISION = "qwen3.5-2b"
GEMMA_SMALL = "gemma-4-e2b-it"
GEMMA = "gemma-4-e4b-it"
READER = "qwen3.5-9b"
EDITOR = "ministral-3-8b-instruct-2512"
LABELS = {GEMMA_SMALL:"Gemma 4 E2B",GEMMA:"Gemma 4 E4B",READER:"Qwen3.5 9B", EDITOR:"Ministral 3 8B", PRIMARY: "Qwen3 4B", LIGHT: "Qwen3 1.7B", ALIAS: "Qwen3 1.7B",
          NEMO: "Nemotron 3 Nano 4B", VISION: "Qwen3.5 2B"}
SPECIALISTS = {GEMMA_SMALL:("e2b",5.5),GEMMA:("e4b",7.5),READER:("read",7.5),EDITOR:("edit",7.0),NEMO: ("nemo",3.64), VISION: ("vision",3.05)}
JOBS = {GEMMA_SMALL:"Кадры и подборка",GEMMA:"Кадры и подборка",READER:"Редактор подборки", EDITOR:"Редактор подборки", PRIMARY:"Текст и код", LIGHT:"Помощник", NEMO:"План и страницы сайта", VISION:"Чтение экрана и кадров"}
LMS = Path.home() / ".lmstudio/bin/lms"


def label_for(name):
    for key,(tag,_) in SPECIALISTS.items():
        if name.startswith("lumo-specialist-"+tag+"-"):
            return LABELS[key]
    return LABELS[name]


class Engines:
    def __init__(self):
        self.online = None
        self.models = {}
        self.loaded = {}
        self.checked = 0
        self.attempted = 0
        self.lock = asyncio.Lock()
        self.lease = asyncio.Lock()

    @property
    def website_author(self):
        """Reuse only an already resident standard instance, never a private lease."""
        if self.online and self.loaded.get(NEMO) and PRIMARY not in self.loaded:
            for entry in self.models.get(NEMO,{}).get("loaded_instances",[]):
                if entry.get("id")==NEMO and entry.get("config",{}).get("context_length",0)>=8192:
                    return NEMO
        return None

    @property
    def status(self):
        return {
            "online": self.online,
            "models": [
                {
                    "name": LABELS[k],
                    "job": JOBS[k]+(" · зрение" if k in (READER,EDITOR) and self.models.get(k,{}).get("capabilities",{}).get("vision") else ""),
                    "available": k in self.models,
                    "loaded": k in self.loaded,
                }
                for k in (PRIMARY, LIGHT, NEMO, VISION, READER, EDITOR, GEMMA_SMALL, GEMMA)
            ],
        }

    async def refresh(self, *, force=False):
        if not force and time.monotonic() - self.checked < 15:
            return
        async with self.lock:
            if not force and time.monotonic() - self.checked < 15:
                return
            try:
                async with (
                    aiohttp.ClientSession(
                        timeout=aiohttp.ClientTimeout(total=1.5)
                    ) as session,
                    session.get(
                        "http://127.0.0.1:1234/api/v1/models", allow_redirects=False
                    ) as response,
                ):
                    response.raise_for_status()
                    rows = (await response.json())["models"]
                    self.models = {r["key"]: r for r in rows}
                    self.loaded = {
                        k: [i["id"] for i in v["loaded_instances"]]
                        for k, v in self.models.items()
                        if v.get("loaded_instances")
                    }
                    self.online = True
            except (
                TimeoutError,
                aiohttp.ClientError,
                OSError,
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
            ):
                self.models, self.loaded, self.online = {}, {}, False
            self.checked = time.monotonic()

    @asynccontextmanager
    async def specialist(self, key, *, film=False):
        """Only borrow a compatible existing model or own a fresh, named instance."""
        tag, threshold = SPECIALISTS[key]
        async with self.lease:
            await self.refresh(force=True)
            details = self.models.get(key,{})
            supports = details.get("capabilities",{})
            if not self.online or not details or ((key==VISION or film) and not supports.get("vision")):
                yield None
                return
            for entry in details.get("loaded_instances",[]):
                if entry.get("id")==key and entry.get("config",{}).get("context_length",0)>=4096:
                    yield key
                    return
            compact = film and key==VISION and not (set(self.loaded)-{PRIMARY})
            if compact:
                threshold=2.44
            if (self.loaded and not compact) or not LMS.is_file() or psutil.virtual_memory().available < threshold*2**30:
                yield None
                return
            alias = "lumo-specialist-" + tag + "-" + uuid.uuid4().hex
            try:
                try:
                    await run_worker(str(LMS),"load",key,"--identifier",alias,"-c","2048" if compact else "4096",
                                     "--parallel","1","--ttl","120","-y",timeout=32)
                    await self.refresh(force=True)
                except (RuntimeError,TimeoutError,OSError):
                    yield None
                    return
                yield alias if alias in self.loaded.get(key,[]) else None
            finally:
                # TTL also covers interrupted cold starts. Never unload by model key.
                with suppress(RuntimeError,TimeoutError,OSError):
                    await run_worker(str(LMS),"unload",alias,timeout=12)
                    await self.refresh(force=True)

    async def helper(self, *, short=True):
        # Budget for a short-context 1.7B worker plus memory for the OS and the renderer.
        await self.refresh(force=True)
        if PRIMARY not in self.loaded or LIGHT not in self.models:
            return None
        if LIGHT not in self.loaded:
            free = psutil.virtual_memory().available
            compact = short and free < 2.6 * 2**30
            # LM Studio estimates 1.37 GiB at 2K, 1.50 GiB at 4K. Keep 0.88 GiB free.
            if (
                not LMS.is_file()
                or free < (2.25 if compact else 2.38) * 2**30
                or set(self.loaded) - {PRIMARY}
                or time.monotonic() - self.attempted < 60
            ):
                return None
            self.attempted = time.monotonic()
            try:
                await run_worker(
                    str(LMS),
                    "load",
                    LIGHT,
                    "--identifier",
                    ALIAS,
                    "-c",
                    "2048" if compact else "4096",
                    "--parallel",
                    "1",
                    "--ttl",
                    "240",
                    "-y",
                    timeout=22,
                )
            except (OSError, RuntimeError, TimeoutError):
                return None
            await self.refresh(force=True)
        instance = next(
            (
                v
                for v in self.models.get(LIGHT, {}).get("loaded_instances", [])
                if v["id"] in (LIGHT, ALIAS)
            ),
            None,
        )
        if not instance or (
            not short and instance.get("config", {}).get("context_length", 0) < 4096
        ):
            return None
        return instance["id"]
