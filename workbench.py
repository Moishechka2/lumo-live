"""Generate small local, interactive applications from a project-scoped brief."""

import asyncio
import base64
import hashlib
import html
import io
import json
from pathlib import Path
import re
import time
import zipfile

import aiohttp

from codex_link import Lead, Offline, QuotaPause
import mac_project
from office import schema
from public_sources import PATTERNS, description, license_text as pattern_license, skeleton, data_problem
from skills import profile
from studio import risky
from web_workspace import ROOT, serial, sha, verify_saved, from_previous
from worker_process import run_worker, record_view

FORMAT = schema(
    question=None,
    title=None,
    summary=None,
    pending=None,
    css=None,
    code=None,
    action=None,
    value=None,
    after=None,
)
DELTA = schema(
    question=None,
    title=None,
    summary=None,
    pending=None,
    action=None,
    value=None,
    after=None,
    edits=None,
)
DELTA["properties"]["edits"] = {
    "type": "array",
    "items": schema(file=["code", "css"], match=None, replacement=None),
}
PREFIX = re.compile(r"^\s*(?:codex|кодекс)\s*[:—-]\s*", re.I)
SENSITIVE = re.compile(
    r"(?i)(?:\bsk-[a-zA-Z0-9_-]{18,}|bearer\s+\S+|(?:пароль|password|api[-_ ]?key|токен|token)\s*[:=]\s*\S+|-----BEGIN [^\n]*PRIVATE KEY|/Users/[^/]+/)"
)
INSTRUCTION = """Создай полностью работающий локальный сайт или приложение по мысли. Отвечай только запрошенным JSON. Код будет исполняться БЕЗ браузерного DOM, внутри QuickJS. Никаких внешних операций. Главная цель — полезный законченный результат со всеми запрошенными действиями.
code — обычный JavaScript без markdown. Объяви функцию view(state,action,value,fields), меняющую объект state непосредственно и возвращающую НЕПУСТУЮ СТРОКУ HTML для ВЕСЬ ЭКРАН. Каждый вызов получает новый чистый контекст, межэкранные данные хранятся только в state (обычный JSON). Первый вызов action='init', может прийти уже сохранённое состояние. Другие вызовы — только от пользователя. Помощники и константы можно объявлять в этом файле. Не объявляй переменную state на верхнем уровне. Экранируй любые вставляемые пользовательские строки. Нет document, window, storage, require, console, DOM API, сеть, таймеры, eval, new Function, import недоступны. Кнопки вызывают новый view с action и value СТРОКАМИ: <button data-action="show" data-value="a">…</button>. Все кнопки реальные. Для переходов только такие кнопки. Для форм <form data-action="add"><input name="name" required><button>Добавить</button></form>. По действию fields содержит текущие значения всех именованных input, select и textarea (checkbox — boolean, остальные строки). Для немедленного фильтра input name="q" data-live="search" и select name="cat" data-action="filter". Не теряй текст при перерисовке, поле обязано сохранять фокус через свой name. Один экран за раз. Можно использовать details, summary, progress, таблицы. Без a, img, iframe, script, style, любых on*, href, URL, форм оплаты и ввода паролей. Не сохраняй персональные данные, не обещай внешних действий. Локальный вариант при явно запрошенной внешней услуге пометь в pending конкретным ограничением.
css — весь адаптивный CSS без тегов. Оболочка в Shadow DOM, начинай с .app вместо :root/html/body, можно вложенные main, header, footer. Глобально задан box-sizing:border-box. Без импортов и url(). Желательно page transition, hover и focus для управления. Улучши содержание, типографику и цвет, придумай индивидуальный визуальный стиль. Важна полноценная иллюстрация или выразительная композиция в первом экране. Можно нарисовать свои inline SVG с viewBox через path, rect, text, g, circle, line, ellipse, polygon, transform, stroke-width, fill, opacity, без defs, use, градиентов по ссылке. Избегай шаблонного набора карточек, смайлов, стены текста и сухой инструкции по проекту. Хорошо на 1280×760 и 390×844, всё помещается, кнопки видны. Пользователь сразу работает. Без вымышленных отзывов или статистики.
question — обязательная пустая строка, если задание понятно. Только при критической неопределённости задай один простой вопрос без кода и верни остальные поля пустыми. title — короткое имя. summary — одна конкретная фраза о том, что доступно. pending — чего не хватает по исходному запросу, пустая строка если всё реализовано локально. action и value — атрибуты доступной без ввода основной кнопки с первого экрана, текст value='' если нет. after — короткая дословная НОВАЯ видимая строка после этого клика, которой нет на первом экране. Будь точен, регистр важен. Не добавляй отдельную тестовую кнопку. Все тексты интерфейса по-русски, если не просят другое.
"""


def verify_model(data):
    if (
        not isinstance(data, dict)
        or set(data) != set(FORMAT["required"])
        or not all(isinstance(s, str) for s in data.values())
    ):
        raise ValueError("Неверный формат ответа разработчика.")
    if (
        len(data["title"]) > 110
        or len(data["code"]) > 82000
        or len(data["css"]) > 30000
        or any(
            not data[key].strip()
            for key in ("title", "summary", "action", "after", "code", "css")
        )
        or re.search(r"(?i)@import|url\s*\(|</style|image-set\s*\(", data["css"])
        or not re.search(r"\bfunction\s+view\s*\(", data["code"])
    ):
        raise ValueError("Программист вернул несовместимый формат проекта.")
    return data


def revise_design(prior, delta):
    """Apply unambiguous replacements to a copy. Nothing can alter the saved version."""
    data = {
        name: delta[name] for name in FORMAT["required"] if name not in ("code", "css")
    }
    if data["question"].strip():
        return data
    data.update(css=prior["css"], code=prior["code"])
    if not isinstance(delta["edits"], list) or not 1 <= len(delta["edits"]) <= 64:
        raise ValueError("Нет применимых правок.")
    for edit in delta["edits"]:
        key, old, new = edit["file"], edit["match"], edit["replacement"]
        if key not in ("code", "css") or not old or data[key].count(old) != 1:
            raise ValueError("Нужно однозначное место для правки.")
        data[key] = data[key].replace(old, new, 1)
        if len(data[key]) > 90000:
            raise ValueError("Превышен размер файла.")
    if data["code"] == prior["code"] and data["css"] == prior["css"]:
        raise ValueError("Изменения не внесены.")
    return verify_model(data)


MULTI_PAGE = re.compile(r"(?i)многостранич|отдельн\w*\s+(?:страниц|адрес)|multi[- ]?page")
PAGE_RULES = """
Для многостраничного сайта храни экран в state.page. Имя страницы — от 1 до 31 знака, строчные
латинские буквы, цифры и подчёркивания, начни с буквы. Назови первую страницу home. Переход на
страницу — кнопка с data-action, равным новому имени страницы. В карточке храни номер в state.id
как целое число из data-value. При init открывай указанную страницу с её заголовком h1, даже из
пустого состояния. Каждая публичная страница должна открываться без заполнения форм и оплаты."""
LOCAL_PAGES = """
Это сайт. Напиши ВСЕ запрошенные страницы внутри одного html. В initial только {"page":"home"}
и другие действительно нужные данные верхнего уровня. Никогда не вкладывай state внутрь initial.
В html вставь общую навигацию с видимыми кнопками для КАЖДОЙ страницы, включая главную.
После меню вставь условие в шаблонной строке для КАЖДОЙ страницы. Синтаксис отдельной ветки
${state.page==='home' ? `<section><h1>Название</h1><p>Описание</p></section>` : ''}
Напиши свои заголовки и полное содержание под задачу. Ровно один видимый h1 на странице.
В after напиши только новый заголовок h1 после первого перехода. Оформление только на CSS.
Никаких адресов, http, ссылок на файлы, фотографий или url() даже в CSS. Используй цвет и линии."""


def multi_page(changes):
    return any(MULTI_PAGE.search(item.get("request", "")) for item in changes)


def missing_content(design):
    """A usable click is insufficient if the host had to omit authored content."""
    code = design["code"]
    if re.search(r"(?i)<(?:img|iframe|video|audio|picture|object|embed)\b|\burl\s*\(", code):
        return "Часть материалов недоступна в автономном режиме. Проверьте содержимое страниц."
    return ""


def validate_routes(pages):
    if not isinstance(pages, list) or not 2 <= len(pages) <= 16:
        raise ValueError("Нет набора отдельных страниц.")
    names = set()
    for i, item in enumerate(pages):
        if not isinstance(item, dict) or set(item) - {"page", "slug", "id"}:
            raise ValueError("Неверные поля страницы.")
        name = item.get("page")
        if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_]{0,30}", name):
            raise ValueError("Неверное имя страницы.")
        if "id" in item:
            if not i or type(item["id"]) is not int or not 0 <= item["id"] <= 999999:
                raise ValueError("Неверный номер карточки.")
            name += "-" + str(item["id"])
        if item.get("slug") != name or name in names or (i and name == "index"):
            raise ValueError("Неверный адрес страницы.")
        names.add(name)
    return pages


async def site_pages(data, changes):
    if not multi_page(changes):
        return []
    try:
        listing = await run_worker("node", ROOT / "site_routes.cjs", timeout=6,
                                   payload=serial({"source": data["code"]}))
        return validate_routes(json.loads(listing))
    except (ValueError, OSError, RuntimeError, TimeoutError):
        # A partial site remains inspectable, with its missing capability visible.
        return []


def package(data, key, changes, pages=None):
    verify_model(data)
    if pages:
        validate_routes(pages)
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Неизвестный проект.")
    runtime = (ROOT / "workbench.js").read_text().replace("</script", "<\\/script")
    license_text = (ROOT / "ENGINE-LICENSE.txt").read_text()
    pattern = changes[0].get("pattern") if changes else None
    if pattern in PATTERNS:
        license_text += "\n\n"+description(pattern)["url"]+"\n"+pattern_license(pattern)
    runtime += (
        "\n/*\n"
        + license_text.replace("*/", "* /").replace("</script", "<\\/script")
        + "\n*/"
    )
    runtime = runtime.replace("\r\n", "\n").replace("\r", "\n")
    digest = base64.b64encode(hashlib.sha256(runtime.encode()).digest()).decode()
    csp = f"default-src 'none'; script-src 'sha256-{digest}' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; worker-src blob:; base-uri 'none'; form-action 'none'"
    def content(entry=""):
        design = dict(css=data["css"], code=data["code"], key=key)
        if pages:
            design.update(pages=pages, entry=entry)
        return json.dumps(design,ensure_ascii=False).replace("<", r"\u003c")
    body = content()
    page = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{html.escape(data["title"])}</title><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{csp}"><style>body{{margin:0}}#notice{{margin:24px;padding:1em;font:16px/1.5 system-ui;color:#172131}}</style></head><body data-status="loading"><div id="notice" role="status">Открываю проект…</div><div id="product"></div><script type="application/json" id="design">{body}</script><script>{runtime}</script></body></html>'''.encode()
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", page)
        z.writestr("src/view.js", data["code"])
        z.writestr("src/style.css", data["css"])
        z.writestr(
            "project.json",
            serial({k: v for k, v in data.items() if k not in ("css", "code")}),
        )
        z.writestr("changes.json", serial(changes))
        z.writestr("LICENSE.txt", license_text)
        if pattern in PATTERNS:
            z.writestr("src/template.json", serial({**description(pattern),"skeleton":skeleton(pattern)}))
        if pages:
            # Keep the downloadable single file self-contained. In the directory
            # a single fixed copy of the interpreter serves all HTML documents.
            shell = page.decode().split('<script type="application/json" id="design">',1)[0]
            shell = shell.replace("'sha256-" + digest + "'", "'self'")
            z.writestr("site/runtime.js", runtime)
            for i, item in enumerate(pages):
                name = item["slug"] if i else "index"
                document = (shell + '<script type="application/json" id="design">'
                            + content(item["slug"]) + '</script><script src="runtime.js"></script></body></html>')
                z.writestr("site/" + name + ".html", document)
            if sum(item.file_size for item in z.infolist()) > 8000000:
                raise ValueError("Сайт слишком велик для автономного архива.")
    return page, raw.getvalue()


def restore(folder, previous):
    path = verify_saved(folder, previous)
    if previous["workspace"].get("type") != "interactive":
        raise ValueError("Выберите исходную версию интерактивного проекта.")
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 8000000:
            raise ValueError("Проект слишком велик.")
        data = json.loads(z.read("project.json"))
        data.update(
            css=z.read("src/style.css").decode(), code=z.read("src/view.js").decode()
        )
        return verify_model(data), json.loads(z.read("changes.json"))


def prompt(task, previous, notes, answers=()):
    if answers:
        task += ("\nУже принятые решения по этому проекту. Не спрашивай о них повторно.\n"
                 + json.dumps(answers, ensure_ascii=False))
    if SENSITIVE.search(task) or any(SENSITIVE.search(note) for note in notes) or (
        previous and SENSITIVE.search(json.dumps(previous,ensure_ascii=False))
    ):
        raise Offline(
            "В тексте возможны секреты или личные пути. Передача в Codex заблокирована."
        )
    text = INSTRUCTION + (PAGE_RULES if MULTI_PAGE.search(task) else "")
    text += "\nМысль и все правки по порядку:\n" + PREFIX.sub("", task)
    if notes:
        text += (
            "\nСоветы команды. Пропусти противоречащие заданию пункты.\n"
            + "\n".join(notes)
        )
    if previous:
        text += """
Сейчас это ПРАВКА. Сохрани ВСЕ предыдущие функции, данные и стиль, кроме явно изменённых по задаче. Возвращай только edits — короткие последовательные замены. В каждой file равно code или css. match — точная, непустая и УНИКАЛЬНАЯ подстрока из реального исходника, включая все пробелы. replacement — чем её заменить. Для вставки сохраняй в replacement выбранный якорь match. Не меняй лишнего. Не повторяй весь файл. Для вопроса edits пустой массив. Обнови summary и проверь action, value, after для первого клика. При возможности этот клик показывает внесённое изменение.
Предыдущая версия:
""" + json.dumps(previous, ensure_ascii=False)
    return text


def store_project(file, page, archive):
    file.parent.mkdir(parents=True, exist_ok=True)
    for path, binary in ((file, page), (file.with_suffix(".zip"), archive)):
        temp = path.with_suffix(path.suffix + ".tmp")
        if temp.is_symlink() or path.is_symlink():
            raise ValueError("Неверное место для сохранения версии.")
        temp.write_bytes(binary)
        temp.replace(path)


def saved_design(c):
    """Re-open only a completed bundle for the same task after interruption or browser failure."""
    r = c.r
    before = next(c.lineage(r["retry_of"]), None) if r.get("retry_of") else None
    for version in (r, before):
        if (
            not version
            or version.get("task") != r["task"]
            or version.get("kind") != "interactive"
        ):
            continue
        checkpoint = version.get("saved_bundle")
        if not checkpoint or not re.fullmatch("[a-f0-9]{32}", version["id"]):
            continue
        path = c.output / (version["id"] + ".zip")
        if (
            path.is_symlink()
            or not path.is_file()
            or sha(path.read_bytes()) != checkpoint
        ):
            raise ValueError("Сохранённые исходники изменились.")
        with zipfile.ZipFile(path) as z:
            data = json.loads(z.read("project.json"))
            data.update(
                css=z.read("src/style.css").decode(),
                code=z.read("src/view.js").decode(),
            )
            return verify_model(data)


POLICY = "default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval'; worker-src blob:; style-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
ROLES = [
    "Координатор",
    "Аналитик",
    "Дизайнер",
    "Программист",
    "Сборщик",
    "Браузер",
    "Проверяющий",
]


def deferred_context(r):
    """Bind the pending hand-off to inputs that were authorized on this branch."""
    data = {field: r.get(field) for field in (
        "id", "task", "mode", "kind", "revision", "answers", "parent", "retry_of",
        "local_code", "requests_codex", "codex_authorized", "approved_plan",
        "workspace_base", "design_notes", "local_draft", "draft_attempted",
        "selected", "addressed", "crew", "note_id",
    )}
    return sha(json.dumps(data, sort_keys=True, ensure_ascii=False).encode())


def draft_folder(output):
    folder = output / "Черновики"
    if output.is_symlink() or folder.is_symlink():
        raise ValueError("Папка локального черновика изменилась.")
    return folder


def checked_draft(output, r):
    record = r["local_draft"]
    if record.get("id") != r["id"] or record.get("checks") != 3:
        raise ValueError("Локальная версия относится к другой задаче.")
    design, steps = restore(draft_folder(output), record)
    if not steps or steps[-1].get("id") != r["id"]:
        raise ValueError("Нужная версия локального проекта не найдена.")
    return design


def draft_proof(output, r):
    """Bind the three successful checks to the saved captures and checker version."""
    frames = r.get("frames", [])
    if len(frames) != 3 or not frames[1].get("click") or not frames[2].get("mobile"):
        return None
    try:
        stamps = []
        for frame in frames:
            name = frame.get("image", "")
            if not re.fullmatch(re.escape(r["id"]) + r"-view-\d{1,24}\.jpg", name):
                return None
            picture = output / name
            if picture.is_symlink() or picture.stat().st_size > 5000000:
                return None
            stamps.append(sha(picture.read_bytes()))
        return sha(serial([frames, stamps, POLICY, sha((ROOT / "workbench_check.cjs").read_bytes())]))
    except OSError:
        return None


def review_patch(draft, response):
    if response.get("edits") == [] and not response.get("question", "").strip():
        if any(response.get(k) != draft[k] for k in DELTA["required"] if k != "edits"):
            raise ValueError("Проверяющий изменил описание без правки исходников.")
        return draft
    return revise_design(draft, response)


async def check_build(c, design, local, local_project, page_file, key, changes, *, provisional=False):
    """Only approve bytes assembled for this run, even if a file changes during checks."""
    r = c.r
    digests = None
    r.pop("screen", None)
    r.pop("frames", None)
    async def assemble():
        nonlocal digests
        pages = await site_pages(design, changes)
        r["site_pages"] = pages
        page, archive = await asyncio.to_thread(package, design, key, changes, pages)
        if not provisional and r.get("local_draft") and not r.get("saved_bundle"):
            # Never overwrite output that somebody edited while the office waited.
            verify_saved(c.output, r["local_draft"])
        store_project(page_file, page, archive)
        digests = (sha(page), sha(archive))
        if not provisional:
            r["saved_bundle"] = digests[1]
        return (f"Созданы автономная страница и ZIP с исходниками. Версия {len(changes)}."
                + (f" В папке site отдельных страниц — {len(pages)}." if pages else ""))

    await c.call(
        4,
        "Собирает проект в изолированном движке",
        None,
        None,
        tool=assemble,
        sources=(3,),
    )
    report = []

    def on_step(line):
        item = json.loads(line)
        report.append(item["msg"])
        r["agents"][5]["text"] = "\n".join(report)
        record_view(r, item, len(report))

    async def browser():
        report.clear()
        probe = {k: design[k] for k in ("action", "value", "after")}
        await run_worker(
            "node",
            ROOT / "workbench_check.cjs",
            page_file,
            timeout=17,
            payload=serial(dict(**probe, policy=POLICY, local=local, multi=multi_page(changes))),
            on_step=on_step,
        )
        return "\n".join(report)

    while True:
        try:
            await c.call(
                5,
                "Открывает проект и проверяет основной сценарий",
                None,
                None,
                tool=browser,
                sources=(4,),
            )
            break
        except (OSError, TimeoutError, RuntimeError) as err:
            detail = str(err.args[-1]).strip() if isinstance(err, RuntimeError) and err.args else "Не удалось открыть Chrome."
            r["result"] = "Нужна доработка. " + detail[:320]
            c.event(5, r["result"])
            if (not local or r.get("mac_repair") or not isinstance(err, RuntimeError)
                    or not detail.startswith(("Первый экран ·", "Основное действие ·", "Телефон ·"))):
                return None
            r["mac_repair"] = {"issue": detail[:320], "passed": list(report)}
            r["total"] += 2
            try:
                # The candidate is never run by Python or Node. Only the isolated host
                # can interpret it. A changed program invalidates its previous checks.
                patched = await local_project(design, detail)
                if patched == design:
                    c.event(3, "Программа осталась прежней. Повтор проверки пропущен.")
                    return None
                design = patched
                r.pop("screen", None)
                r.pop("frames", None)
                await c.call(4, "Собирает исправленную версию", None, None,
                             tool=assemble, sources=(3,))
            except (TimeoutError, KeyError, ValueError, TypeError, OSError, aiohttp.ClientError):
                c.event(3, "Не удалось исправить проект на Mac. Причина проверки сохранена.")
                return None

    async def review():
        if len(report) != 3:
            raise ValueError("Неполный результат браузера.")
        return "Три сценария пройдены. " + (
            missing_content(design) or design["pending"] or "Проект работает локально."
        ) + await c.visual_note(6)

    await c.call(
        6,
        "Сопоставляет результат с задачей",
        None,
        None,
        tool=review,
        sources=(1, 3, 5),
    )
    for path, digest in zip((page_file, page_file.with_suffix(".zip")), digests):
        if path.is_symlink() or sha(path.read_bytes()) != digest:
            raise ValueError("Исходники изменились во время проверки.")
    return design, digests


async def develop(c, parallel):
    from screen_movie import sample

    r = c.r
    if r.get("deferred_context") and (
        r["deferred_context"] != deferred_context(r) or not r.get("codex_authorized")
        or r.get("local_code") or not r.get("requests_codex")
    ):
        r["result"] = "Изменились задача или разрешение на передачу. Сверка в Codex остановлена."
        return c.finish("Нужна доработка")
    r.update(
        kind="interactive",
        total=len(ROLES),
        agents=[
            dict(**profile(a), active=False, status="Ожидание", text="") for a in ROLES
        ],
    )
    previous = from_previous(c)
    task = r["task"]
    local = bool(mac_project.LOCAL.match(task) or r.get("local_code")
                 or (previous and previous.get("local_code")))
    r["local_code"] = local
    exhibit = sample(task) if not previous and not r.get("revision") else None
    design = saved_design(c)
    if exhibit and not design:
        design = verify_model(
            json.loads((ROOT / "exhibits" / (exhibit + ".json")).read_text())
        )
    r["requests_codex"] = not (local or design)
    r["plan"] = [
        "Уточнить сценарии и визуальное направление на Mac",
        (
            "Открыть готовые исходники на Mac без запроса к Codex"
            if design
            else "Написать код в Qwen и проверить на этом Mac. Передачи в Codex нет."
            if local
            else "Передать в Codex через ChatGPT только задачу, правки, рекомендации и код этого проекта. При паузе по лимиту подготовить на Mac черновик нового приложения и передать его код на проверку после сброса."
        ),
        "Собрать локальный результат и провести три коротких проверки в Chrome",
    ]
    consent = not local and bool(
        PREFIX.match(task) or (previous and previous.get("codex_authorized"))
    )
    if (
        r["mode"] == "Assistant"
        or (not consent and r["requests_codex"])
        or risky(r.get("revision") or r["task"])
    ):
        await c.confirm()
    r["codex_authorized"] = consent or r["requests_codex"]
    prior = None
    changes = []
    if previous:
        r["workspace_base"] = previous["id"]
        prior, changes = restore(c.output, previous)
    draft = None
    if r.get("local_draft") and not design and not local:
        try:
            verify_saved(c.output, r["local_draft"])
            draft = checked_draft(c.output, r)
        except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile):
            r["result"] = "Локальный черновик изменился или недоступен. Передача в Codex остановлена."
            return c.finish("Нужна доработка")
    if not mac_project.LOCAL.sub("", PREFIX.sub("", task)).strip():
        await c.ask(
            "Какой сайт или приложение сделать и что в нём нужно уметь?", agent=1
        )
    if SENSITIVE.search(task):
        r["result"] = (
            "В тексте возможны секреты или личные пути. Уберите их перед сборкой проекта."
        )
        return c.finish("Нужна доработка")
    change = r.get("revision") or task
    changes.append(dict(id=r["id"], request=change))
    key = changes[0]["id"]
    page_file = c.output / (r["id"] + ".html")

    async def lead():
        return " · ".join(r["plan"]) + f". Версия {len(changes)}."

    await c.call(0, "Собирает команду проекта", None, None, tool=lead)
    notes = r.setdefault("design_notes", {})
    if not design and not prior and not r.get("deferred_context"):
        rows = await c.library.for_job(r, "interactive", network=c.engines is not None)
        template = next((v for v in rows if v["kind"]=="Шаблон"),None)
        if template:
            blocks = skeleton(template["key"])
            order = ", ".join(blocks[k][0]+"."+blocks[k][1].split()[0] for k in ("nav","hero","grid","card","footer"))
            if "2" not in notes:
                notes["2"] = (template["detail"]+". Адаптируй под задачу композицию «"
                              +template["title"]+"» ("+template["license"]+"). Блоки "+order
                              +". Сохрани требуемые действия и тексты. Пиши свой локальный CSS.")
            changes[-1]["pattern"] = template["key"]
        if issue := data_problem(rows):
            r["result"]=issue
            return c.finish("Нужна доработка")
        summaries = [v["summary"] for v in rows if v.get("summary")]
        if summaries and "1" not in notes:
            notes["1"] = "Сохрани дату, единицы и название источника. " + " ".join(summaries)

    async def suggest(i):
        title, role = [
            (
                "Планирует путь пользователя",
                "Опиши главный пользовательский путь с работающими действиями.",
            ),
            (
                "Выбирает композицию",
                "Предложи выразительную композицию и визуальную деталь под задачу.",
            ),
        ][i - 1]
        if design or r.get("deferred_context") or str(i) in notes:

            async def retained():
                return notes.get(str(i)) or "Использую принятый вариант проекта."

            return await c.call(
                i, "Учитывает решение команды", None, None, tool=retained, sources=(0,)
            )
        try:
            async with asyncio.timeout(30):
                ans = await c.call(
                    i,
                    title,
                    "Ты участник команды. Дай короткий совет разработчику по-русски, максимум 240 символов. Не добавляй функций и фактов от себя.",
                    role + "\nЗадача. " + mac_project.LOCAL.sub("", PREFIX.sub("", task))[:2850],
                    schema(advice=None),
                    155,
                    sources=(0,),
                )
            txt = ans["advice"].strip()[:420]
            if txt and not SENSITIVE.search(txt):
                notes[str(i)] = txt
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, OSError):
            c.event(i, "Локальный совет недоступен. Исходная задача сохранена.")

    await c.team(suggest, [1, 2], parallel)

    async def local_project(base, failure=""):
        authored = r.get("mac_source") if failure else (previous or {}).get("mac_source")
        if authored and mac_project.project(authored) == base:
            base = authored
        data = await c.call(
            3,
            "Исправляет код по проверке" if failure else "Пишет приложение на Mac",
            mac_project.RULES + (PAGE_RULES + LOCAL_PAGES if multi_page(changes) else ""),
            mac_project.brief(PREFIX.sub("", task), base, failure, [notes[k] for k in sorted(notes)]),
            mac_project.PROJECT, 2900, sources=(5,) if failure else (0, 1, 2),
        )
        # Set the expected result before opening Chrome. The reviewer sees neither
        # the author's answer, event handlers nor any browser output.
        current = r.get("mac_source") or {}
        if failure and all(data[k] == current.get(k) for k in ("action", "value")):
            data["after"] = current["after"]
        else:
            r["total"] += 1
            expected = await c.call(
                6, "Определяет результат первого нажатия до запуска",
                mac_project.TESTER, mac_project.expectation(PREFIX.sub("", task), data),
                mac_project.EXPECT, 110, sources=(0, 3),
            )
            value = expected["after"].strip()
            if value and value not in ("-", "—", "–") and "${" not in value:
                data["after"] = value
        candidate = verify_model(mac_project.project(data))
        r["mac_source"] = data
        return candidate

    async def write():
        nonlocal design
        agent = r["agents"][3]
        if design:
            agent.update(engine="Сохранённые исходники")
            return "Продолжаю с сохранённого кода. Запрос к Codex не нужен."
        agent.update(engine="Codex · ChatGPT", text="Получаю остаток двух лимитов")

        def progress(n):
            agent["text"] = f"Получено {n:,} знаков исходного кода".replace(",", " ")

        text = prompt(task, draft or prior, [notes[k] for k in sorted(notes)], r.get("answers"))
        if draft:
            text += """
Ты проверяешь локальный черновик команды. Chrome уже проверил загрузку, одно действие и мобильный экран. Проверь смысл задания, все ветки действий, управление и визуальные недостатки. Исправь ошибки конкретными edits. Если всё верно, верни edits=[] и сохрани каждое из остальных полей без изменения. Не добавляй утверждений о выполненных тобой действиях на компьютере."""
        async with Lead(c.output.parent) as session:
            response = await session.write(
                text, DELTA if (prior or draft) else FORMAT, progress, timeout=540
            )
            design = (review_patch(draft, response) if draft else
                      revise_design(prior, response) if prior else response)
        r.pop("deferred_context", None)
        if design.get("question", "").strip():
            return design["question"][:360]
        verify_model(design)
        if draft:
            r["draft_review"] = "Принят без правок" if design == draft else "Внесены правки"
            c.event(3, "Проверка черновика в Codex · " + r["draft_review"])
        return design["title"] + " · " + design["summary"][:500]

    try:
        if (not local and not design and r.get("codex_resume", 0) > time.time()
                and r.get("codex_authorized")):
            raise QuotaPause(r["codex_resume"])
        if local and not design:
            design = await local_project(prior)
        else:
            await c.call(
                3,
                ("Открывает сохранённый проект" if exhibit else "Восстанавливает исходники")
                if design
                else "Сверяет локальный черновик с заданием в Codex" if draft
                else "Пишет код с учётом истории проекта",
                None,
                None,
                tool=write,
                sources=(0, 1, 2),
            )
    except QuotaPause as pause:
        r["codex_resume"] = pause.resume
        if not (prior or draft or local or r.get("draft_attempted")) and r.get("codex_authorized"):
            c.event(0,"Codex на паузе. Команда подготовит локальную версию.")
            try:
                # This aid is optional. Its failure must not discard the user's
                # place in the queue, or substitute a broken page for the result.
                async with asyncio.timeout(240):
                    candidate = await local_project(None)
                    checked = await check_build(c, candidate, True, local_project,
                                                page_file, key, changes, provisional=True)
                    if checked:
                        candidate, (page_hash, archive_hash) = checked
                        pending = draft_folder(c.output) / page_file.name
                        store_project(pending, page_file.read_bytes(), page_file.with_suffix(".zip").read_bytes())
                        record = dict(id=r["id"], source_hash=page_hash, checks=3,
                                      proof=draft_proof(c.output, r),
                                      workspace=dict(type="interactive", archive_hash=archive_hash,
                                                     title=candidate["title"]))
                        checked_draft(c.output, dict(id=r["id"], local_draft=record))
                        r["local_draft"] = record
                        c.event(5, "Черновик доступен на Mac. Пройдены три проверки в Chrome.")
            except Exception as err:
                # CancelledError propagates, including pause and explicit Stop.
                c.event(3, "Черновик недоступен. Сохранил очередь · " + type(err).__name__)
            finally:
                r.pop("mac_source", None)
                r.pop("mac_repair", None)
            r["draft_attempted"] = True
        r["deferred_context"] = deferred_context(r)
        when = time.strftime("%d.%m в %H:%M", time.localtime(pause.resume))
        r["result"] = ("Черновик Qwen проверен в Chrome. " if r.get("local_draft") else
                       "Задание сохранено. ") + (
            f"Открытый Live проверит оба лимита Codex {when} и продолжит этот же проект. Другие задачи доступны.")
        c.event(3, r["result"])
        return c.finish("В очереди")
    except (Offline, TimeoutError, OSError, ValueError, KeyError, TypeError, aiohttp.ClientError) as err:
        msg = (
            "Qwen не подготовила совместимый проект на Mac. " +
            (str(err)[:160] if isinstance(err, ValueError) else "Проверьте LM Studio.")
            if local else
            str(err)
            if isinstance(err, Offline)
            else "Не удалось получить совместимые исходники от Codex."
        )
        r["result"] = (
            msg
            + " Задача и локальные решения команды сохранены. Можно повторить из истории."
        )
        c.event(3, r["result"])
        return c.finish("Нужна доработка")
    if design.get("question", "").strip():
        question = design["question"].strip()[:360]
        def normalized(s):
            return re.sub(r"\W+", "", s.casefold().replace("ё","е"))
        if any(normalized(q) == normalized(question) for q, _ in r.get("answers", [])):
            r["result"] = "Ответ уже есть в истории проекта. Программист не смог применить его. Можно повторить из истории."
            c.event(3, r["result"])
            return c.finish("Нужна доработка")
        return await c.ask(question, agent=3)

    checked = None
    if draft and design == draft:
        record = r["local_draft"]
        proof = draft_proof(c.output, r)
        original, original_changes = restore(c.output, record)
        pages = await site_pages(design, changes)
        same_engine = sha((await asyncio.to_thread(package, design, key, changes, pages))[0]) == record["source_hash"]
        if (proof and proof == record.get("proof") and same_engine
                and original == design and original_changes == changes):
            r["saved_bundle"] = record["workspace"]["archive_hash"]
            r["total"] = r["done"]
            r["reused_checks"] = True
            r["site_pages"] = pages
            c.event(3, "Код и условия проверки совпадают. Сохранил три проверенных кадра Chrome.")
            checked = design, (record["source_hash"], r["saved_bundle"])
    if checked is None:
        checked = await check_build(c, design, local, local_project, page_file, key, changes)
    if not checked:
        return c.finish("Нужна доработка")
    design, (page_hash, archive_hash) = checked
    count = len(r.get("site_pages", []))
    partial = multi_page(changes) and not count
    missing = missing_content(design)
    r.update(
        workspace=dict(
            type="interactive",
            version=len(changes),
            changes=changes,
            archive_hash=archive_hash,
            files=2 + (count + 1 if count else 0),
            pages=count,
            title=design["title"],
        ),
        artifact=page_file.name,
        source_hash=page_hash,
    )
    r["result"] = (
        design["summary"]
        + (" " + design["pending"] if design["pending"] else "")
        + (f" Отдельных страниц в папке site — {count}. Начните с site/index.html." if count else "")
        + (" Не удалось выделить отдельные страницы. Доступен только черновик." if partial else "")
        + (" " + missing if missing else "")
        + f" Версия {len(changes)}. Проверки в Chrome · 3 из 3."
    )
    c.finish("Черновик" if partial or missing or design["pending"].strip() else "Готово")
