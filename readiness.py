"""Non-executing checks for a draft. No file writes, child processes, network or model calls."""

import os
import re
import shutil
import time
from pathlib import Path

from codex_link import CLIENT, RESERVE
from engines import PRIMARY
from ledger import ENGINEER, FINANCE, SALES, parse
from motion_cards import FF
from movie import _direct, options_for
from projects import explicit, section_request, source_project
from screen_movie import sample
from studio import lesson_rows, risky
from workbench import PREFIX
from mac_project import LOCAL
from public_sources import description, selection

ROOT = Path(__file__).parent.resolve()
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
VOICE = Path("/usr/bin/say")
VAGUE = re.compile(
    r"(?i)(создай|сделай|подготовь|напиши|собери|хочу)( мне)?( красивый| хороший)?( сайт| ролик| видео| проект| текст| игру| презентацию| это| как раньше)?[.! ]*"
)
BROWSER = {"site","school","source_site","lessons","pairs","birds","paper","reef","interactive","ledger","movie"}


def executable(path):
    return bool(path and Path(path).is_file() and os.access(path, os.X_OK))


def _requirements(task, route, addressed):
    """Reuse the same local parsers as the workers for the first step."""
    payload = task.partition(":")[2].strip()
    if route == "interactive" and not LOCAL.sub("", PREFIX.sub("", task)).strip():
        return "Какой сайт или приложение сделать и что в нём нужно уметь?"
    if route == "lessons":
        if not payload:
            return "Прикрепите строки уроков с предметом, темой и заданием."
        lesson_rows(payload)
    elif route == "source_site":
        if not payload:
            return "Нужен текст с заголовком # и разделами ##. Подойдут TXT и MD."
        source_project(payload)
    elif route == "ledger":
        if not payload:
            return "Укажите позиции и цены после двоеточия. Например, краска 450; кисти 200."
        parse(task)
    elif route == "game_request":
        return "Выберите механику игры или закажите текстовое описание."
    elif route == "movie":
        if not re.search(r'[«"][^»"]{1,140}[»"]',task):
            return "Укажите в кавычках название сохранённого проекта для записи."
    elif VAGUE.fullmatch(task):
        return "Уточните тему и желаемый результат."
    elif route == "site":
        section_request(task)
    elif route == "pairs":
        if explicit(task, "pairs").get("pairs", "6") not in ("4","6","8"):
            return "Выберите 4, 6 или 8 пар."
    elif route == "video":
        count=options_for(task,addressed)["count"]
        if not 1 <= count <= 8:
            return "Укажите от 1 до 8 сцен."
        _direct(task, [], count)
    return ""


def _model(route, task, roles, addressed):
    if route == "interactive":
        return bool(LOCAL.match(task))
    if route in {"text","site","reef"}:
        return True
    if route == "ledger":
        return bool(set(roles) - {"Координатор","Сборщик","Проверяющий","Браузер",FINANCE,ENGINEER,SALES})
    if route == "video":
        count=options_for(task,addressed)["count"]
        return not (1 <= count <= 8 and _direct(task, [], count))
    return False


def inspect_draft(core, task, mode, route, addressed, roles, option=None, quota=None):
    """A missing tool is different from a user choice or a stale quota snapshot."""
    files, tools, missing, caveats = [], [], [], []
    question = ""
    if option:
        question = option[0]+" Можно подготовить «"+option[1]+"»."
        route = "alternative"
    elif route == "address":
        question = "Уточните имя сотрудника и поручение."
    else:
        try:
            question = _requirements(task, route, addressed)
        except ValueError as exc:
            question = str(exc)[:220]
    def require(label, ok):
        (tools if ok else missing).append(label)
    sends = route == "interactive" and not sample(task) and not LOCAL.match(task)
    confirm = mode == "Assistant" or risky(task) or (sends and not PREFIX.match(task))
    if route in {"interactive","school"}:
        files = ["HTML", "ZIP с исходниками"]
    elif route == "ledger":
        files = ["HTML", "XLSX", "CSV из таблицы"]
    elif route in {"video","movie"}:
        files = ["MP4", "Дорожки и раскадровка ZIP"] if route=="movie" else ["MP4"]
    elif route == "lessons":
        files = ["HTML", "PPTX и ZIP по запросу"]
    elif route == "site" and explicit(task, "site").get("layout")=="страницы":
        files = ["HTML","ZIP по запросу"]
    elif route not in {"address","alternative","game_request"}:
        files = ["HTML"]
    if route in BROWSER:
        require("Chrome", executable(CHROME))
        require("Node.js", executable(shutil.which("node")))
        require("Playwright", (ROOT / "node_modules/playwright/package.json").is_file())
    if route in {"video","movie"}:
        require("FFmpeg", executable(FF))
        if route == "movie" or options_for(task,addressed)["voice"]:
            require("Синтез речи macOS",executable(VOICE))
            caveats.append("Доступность голоса Milena проверяется при озвучке.")
        if route == "movie":
            require("Запись экрана проекта",executable(ROOT / "pw-tools/ffmpeg-1013/ffmpeg-mac"))
            caveats.append("Источник проверяется при открытии сохранённой версии.")
        else:
            caveats.append("Анимация титров. Без съёмки и монтажа ваших клипов.")
    if route == "school":
        require("Материалы уроков", (ROOT / "school").is_dir())
        caveats.append("Материалы из локальной библиотеки. Оригиналы учебников не сверены.")
        caveats.append("Если Qwen недоступна, сохранятся исходные настройки оформления.")
    if route == "interactive" and sample(task):
        require("Пример", (ROOT / "exhibits" / (sample(task)+".json")).is_file())
        caveats.append("Откроется готовый пример из библиотеки.")
    if route == "interactive" and LOCAL.match(task):
        caveats.append("Qwen напишет код на этом Mac. Правки тоже останутся на Mac.")
    if files:
        dest=core.output if core.output.exists() else core.output.parent
        if not dest.is_dir() or not os.access(dest,os.W_OK|os.X_OK):
            missing.append("Запись в папку результатов")
    if route in {"site","interactive","school"}:
        caveats.append("Локальная версия без публикации.")
    if not question and not (route == "interactive" and sample(task)):
        names = [description(k)["title"] for k in selection(task, route)]
        if names:
            caveats.append("Библиотека · " + ", ".join(names) + ".")
    if not question and _model(route,task,roles,addressed):
        engines=core.engines
        if engines is None or engines.online is None or time.monotonic()-engines.checked>40:
            caveats.append("Статус Qwen не проверен.")
        elif route=="site" and getattr(engines,"website_author",None):
            tools.append("Nemotron 3 Nano 4B")
            caveats.append("Для длинных текстов может понадобиться Qwen 4B.")
        elif not engines.online or PRIMARY not in engines.models:
            missing.append("Qwen 4B в LM Studio")
        elif PRIMARY not in engines.loaded:
            caveats.append("Qwen 4B установлена, но ещё не загружена.")
        else:
            tools.append("Qwen 4B")
    paused=False
    if sends:
        require("Клиент Codex",executable(CLIENT))
        if quota:
            left=min(quota["primary"][0],quota["secondary"][0])
            paused=not quota["allowed"] or left<=RESERVE
            caveats.append(("Лимит на паузе. " if paused else "") +
                "Снимок на "+time.strftime("%H:%M",time.localtime(quota["checked"]))+
                f" · 5 ч {quota['primary'][0]}% · неделя {quota['secondary'][0]}%.")
        else:
            caveats.append("Свежих лимитов нет. Codex проверит их перед работой.")
        caveats.append("В ChatGPT уйдут задание, правки, советы команды и код проекта.")
    if route in {"address","alternative","game_request"}:
        confirm=False
    if route == "text" and risky(task):
        caveats.append("Только локальный документ. Внешние действия не выполняются.")
    reason = "Нужно подтверждение" if confirm else "Работа на Mac"
    if sends:
        reason = "Запрос согласия на Codex" if confirm else "Передача в Codex"
    label = "Нет доступа · "+", ".join(missing) if missing else (
        "Нужно уточнение" if question else "Codex на паузе" if paused else reason)
    return dict(files=files, tools=tools, missing=missing, question=question,
                notes=caveats, confirm=bool(confirm), codex=sends,
                paused=paused, label=label, permission=reason)
