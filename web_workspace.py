"""Versioned web sources. Build using reviewed local files and bounded, data-only model edits."""

import asyncio
import base64
import hashlib
import html
import io
import json
import re
import zipfile
from pathlib import Path

import aiohttp

from office import schema
from engines import NEMO
from contextlib import nullcontext
from skills import profile
from studio import risky
from worker_process import run_worker, record_view

ROOT = Path(__file__).parent.resolve()
COURSE = ROOT / "school"
MODES = {
    "синий": ("#264ecc", "#dfe8ff"),
    "зелёный": ("#176443", "#dbf2dd"),
    "бирюзовый": ("#006874", "#d7f3f1"),
    "фиолетовый": ("#6341ae", "#eadeff"),
    "красный": ("#a52639", "#ffe4df"),
    "оранжевый": ("#97430c", "#ffebc5"),
    "розовый": ("#9b275f", "#ffe1ef"),
}
REFERENCE = {
    "title": "Пятёрка",
    "url": "https://5-rka.ru/",
    "scope": "Публичное описание сервиса. Предмет и класс → тема → набор материалов, показ, рабочий лист, план и задания. Закрытая часть не исследована.",
    "materials": "Четыре предмета для 1–4 классов. Содержание привязано к открытым разборам заданий УМК «Школа России». Оригиналы учебников не сверены. Упражнения для тренировки составлены отдельно.",
}
DEFAULTS = {
    "brand": "Классная",
    "headline": "Уроки для начальной школы",
    "caption": "Презентации и задания по темам УМК «Школа России»",
    "color": "синий",
    "order": "класс",
    "width": "обычная",
    "grade": "все",
    "pick": "m1",
    "label": "Попробовать урок",
}
SUBJECTS = {
    "m": "Математика",
    "r": "Русский язык",
    "w": "Окружающий мир",
    "b": "Литературное чтение",
}
READER = {
    "layout": "reader",
    "brand": "Урок рядом",
    "headline": "Библиотека уроков",
    "caption": "Презентации, планы уроков и тренировки для учителя начальной школы.",
}


def sha(contents):
    return hashlib.sha256(contents).hexdigest()


def serial(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2).encode()


def identified(task):
    """Match teaching intent, not every mention of a school or a domain."""
    return bool(
        (
            re.search(r"(?i)школ[аы]\s+россии|5-rka[.]ru", task)
            or re.search(r"(?i)(?:пят[её]рк|5-?ки\b|5ка\b)", task)
            and re.search(r"(?i)учебн|урок|материал|начальн\w* школ|учител", task)
        )
        and re.search(r"(?i)5-rka[.]ru|пят[её]рк|5-?ки\b|5ка\b|учебник|урок|умк", task)
        and re.search(r"(?i)с+айт|каталог|платформ|сервис", task)
    )


def from_previous(c):
    r = c.r
    key = r.get("parent") or r.get("retry_of")
    return (
        next(
            (v for v in c.lineage(key) if v.get("workspace") and v.get("artifact")),
            None,
        )
        if key
        else None
    )


def verify_saved(folder, row):
    key = row["id"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Неверный номер проекта.")
    data = row["workspace"]
    result = folder / (key + ".html")
    archive = folder / (key + ".zip")
    for f, expected in [(result, row["source_hash"]), (archive, data["archive_hash"])]:
        if f.is_symlink() or not f.is_file() or sha(f.read_bytes()) != expected:
            raise ValueError(
                "Файл проекта изменился или недоступен. Исходная версия сохранена, сборка остановлена."
            )
    return archive


def previous_files(folder, row):
    path = verify_saved(folder, row)
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 40_000_000:
            raise ValueError("Исходники слишком велики.")
        sources = {s[4:]: z.read(s) for s in z.namelist() if s.startswith("src/")}
        config = json.loads(z.read("settings.json"))
    return sources, config


def source_files():
    files = {}
    for f in COURSE.rglob("*"):
        if (
            f.is_file()
            and not f.is_symlink()
            and f.suffix in (".html", ".css", ".js", ".json", ".mp3", ".pptx")
            and not any(s.startswith(".") for s in f.relative_to(COURSE).parts)
        ):
            files[f.relative_to(COURSE).as_posix()] = f.read_bytes()
    return files


def course_data(sources):
    rows = json.loads(
        sources["data.js"].decode().removeprefix("window.LESSONS=").removesuffix(";")
    )
    ids = set()
    for x in rows:
        k = x["id"]
        if (
            not re.fullmatch("[mrbw][1-4]", k)
            or k in ids
            or not x["url"].startswith("https://")
        ):
            raise ValueError("Нет ссылки на источник урока.")
        ids.add(k)
        if not all(
            sources.get(a)
            for a in [f"decks/{k}.pptx", f"materials/{k}.html", *x["audio"]]
        ):
            raise ValueError("Неполный комплект · " + x["title"])
        if (
            len(x["practice"]) != 6
            or len(x["audio"]) != 3
            or not all(q["answer"] for q in x["practice"])
        ):
            raise ValueError("Не все задания проверены.")
    if len(ids) != 16:
        raise ValueError("Каталог неполный.")
    return rows


def update_config(config, note):
    """Resolve unambiguous edits and never silently ignore a second instruction."""
    changed = dict(config)
    for part in re.split(
        r"[;\n]+|\s+и\s+(?=(?:сделай|переименуй|замени|измени|поставь|покажи|добавь|выбери|назови|пусть)\b)",
        note.strip(),
        flags=re.IGNORECASE,
    ):
        part = part.strip(" .!?,")
        if not part:
            continue
        if re.fullmatch(
            r"(?i)(?:выбери|сделай|поставь|включи|переключи)?\s*(?:оформление|дизайн|стиль)?\s*«?урок рядом»?",
            part,
        ):
            changed["layout"] = "reader"
            continue
        if re.fullmatch(
            r"(?i)(?:верни|выбери|включи)?\s*(?:оформление|дизайн|стиль)\s*«?классная»?",
            part,
        ):
            changed.pop("layout", None)
            continue
        color = next(
            (
                k
                for k in MODES
                if re.search(
                    r"\b" + k[:-2].replace("ё", "[её]") + r"\w*\b", part, re.IGNORECASE
                )
            ),
            None,
        )
        grade = re.fullmatch(
            r"(?i)(?:покажи|показывай|открой|выбери|поставь|сделай)?\s*(?:сначала |по умолчанию |первым )?(все|[1-4])(?:[- ]?(?:й|ый|ой|го))?\s*класс(?:а|ы)?(?: по умолчанию| первым)?",
            part,
        )
        value = re.fullmatch(
            r'(?i)(?:поменяй|сделай|измени|замени|переименуй|назови|поставь|задай)?\s*(заголовок|подзаголовок|название|сайт|логотип|название сайта|текст кнопки)(?: на| в| сайта| главной страницы)?\s*[:—-]?\s*[«"]([^»"]{1,110})[»"]',
            part,
        )
        if value:
            field = {
                "заголовок": "headline",
                "подзаголовок": "caption",
                "текст кнопки": "label",
            }.get(value[1].casefold(), "brand")
            val = value[2].strip()
            if (
                not val
                or len(val)
                > {"headline": 45, "brand": 22, "label": 30, "caption": 110}[field]
            ):
                raise ValueError("Слишком длинная надпись. Как её сократить?")
            changed[field] = val
        elif grade:
            changed["grade"] = grade[1].casefold()
        elif re.fullmatch(
            r"(?i)(?:сделай |включи |верни )?(компактн\w*|обычн\w*)\s*(?:режим|каталог|вид|карточки|сетку)?",
            part,
        ):
            changed["width"] = "компактная" if "компакт" in part.lower() else "обычная"
        elif re.fullmatch(
            r"(?i)(?:сгруппируй |отсортируй |расположи |группируй |сортируй )?(?:уроки )?по (?:классам|предметам|алфавиту)",
            part,
        ):
            changed["order"] = (
                "алфавит"
                if "алфавит" in part.lower()
                else "предмет"
                if "предмет" in part.lower()
                else "класс"
            )
        elif color and re.fullmatch(
            r"(?i)(?:(?:сделай|поставь|выбери|замени|поменяй|смени|измени|на|цвет|сайта|акцент|акцентный|тему|темы|оформление|палитру|фон|основной|сайт|шапку|зел[её]н\w*|син\w*|красн\w*|бирюзов\w*|розов\w*|фиолетов\w*|оранжев\w*)\s*)+",
            part,
        ):
            changed["color"] = color
        else:
            raise ValueError(
                "Какую часть сайта изменить? Например, «сделай зелёную тему», заголовок на «Наш класс» или «сначала 3 класс». Для другого функционала сохраню отдельное требование."
            )
    return changed


def pack(sources, settings, rows, changes, reference):
    base = sources["index.html"].decode()

    def read(name):
        return sources[name].decode()

    def b64(name):
        return base64.b64encode(sources[name]).decode("ascii")

    def data(o):
        return json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace(
            "<", r"\u003c"
        )

    e = html.escape
    title = e(settings["brand"])
    base = base.replace("Классная", title)
    heading = e(settings["headline"])
    if settings["headline"] == DEFAULTS["headline"]:
        heading = heading.replace("для ", "для<br>")
    base = re.sub("<h1>.*?</h1>", lambda m: "<h1>" + heading + "</h1>", base, count=1)
    base = base.replace(DEFAULTS["caption"], e(settings["caption"]))
    palette, tint = MODES[settings["color"]]
    css = (
        ":root{--blue:"
        + palette
        + "}.hero{background:"
        + tint
        + "}.intro h1,.mast .logo{overflow-wrap:anywhere}.intro .jump{font-size:15px;font-weight:650;color:var(--blue);padding:11px 6px 6px}.intro .jump:hover{text-decoration:underline}"
    )
    if settings["width"] == "компактная":
        css += " .cover{height:94px}.cover .art{height:81px;margin:6px 0}.copy{padding:10px 14px}.copy h3{font-size:18px;margin:4px 0}"
    base = base.replace(
        "</label>",
        '</label><button class="jump" id="pickLesson" type="button">'
        + e(settings["label"])
        + " →</button>",
        1,
    )
    base = base.replace("</head>", "<style>" + css + "</style></head>")
    base = re.sub(
        r'<link rel="stylesheet" href="([a-z]+\.css)">',
        lambda m: "<style>" + read(m[1]) + "</style>",
        base,
    )
    base = re.sub(r'<script defer src="[a-z]+\.js"></script>', "", base)
    if settings["order"] == "предмет":
        rows.sort(key=lambda x: (x["subject"], x["grade"]))
    elif settings["order"] == "алфавит":
        rows.sort(key=lambda x: x["title"])
    resources = {
        x["id"]: [
            b64("decks/" + x["id"] + ".pptx"),
            read("materials/" + x["id"] + ".html"),
            [b64(a) for a in x["audio"]],
        ]
        for x in rows
    }
    actions = """document.querySelector('#pickLesson').onclick=()=>{
      const cards=[...document.querySelectorAll('article[data-id]')];
      const pick=cards.find(a=>a.dataset.id===LUMO_OPTIONS.pick)||cards[0];
      if(pick)pick.querySelector('.open').click();
      else document.querySelector('#search').focus();
    };if(LUMO_OPTIONS.grade!=='все')document.querySelector('[data-grade="'+LUMO_OPTIONS.grade+'"]').click();"""
    code = (
        "const LUMO_OPTIONS="
        + data(settings)
        + ";\nwindow.LESSONS="
        + data(rows)
        + ";\nwindow.BUNDLES="
        + data(resources)
        + ";\n"
        + read("timer.js")
        + ";\n"
        + read("app.js")
        + ";\n"
        + actions
    )
    page = base.replace(
        "</body>",
        "<script>" + code.replace("</script", "<\\/script") + "</script></body>",
    ).encode()
    if settings.get("layout") == "reader":
        from source_pack import render_course

        page = render_course(
            sources, rows, lambda k: read("reader/" + k), settings
        ).encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in sources.items():
            z.writestr("src/" + name, value)
        z.writestr("index.html", page)
        z.writestr("settings.json", serial(settings))
        z.writestr("history.json", serial(changes))
        z.writestr("research.json", serial(reference))
    return page, archive.getvalue()


def prepared(c, r):
    base = from_previous(c)
    if base:
        files, config = previous_files(c.output, base)
        history = list(base["workspace"]["changes"])
        return files, config, history, base
    settings = dict(DEFAULTS)
    if re.search(r"(?i)урок рядом|для (?:себя|личного)|личн\w* (?:учебн\w* )?с+айт|мой класс", r["task"]):
        settings.update(READER)
    return source_files(), settings, [], None


async def build_school(c, parallel):
    r = c.r
    roles = [
        "Координатор",
        "Исследователь",
        "Методист",
        "Дизайнер",
        "Редактор",
        "Программист",
        "Браузер",
        "Проверяющий",
    ]
    r["agents"] = [
        dict(**profile(a), active=False, status="Ожидание", text="") for a in roles
    ]
    r["total"] = len(roles)
    r["kind"] = "school"
    r["plan"] = [
        "Сопоставить мысль с исследованием открытой части 5-rka.ru",
        "Собрать учебный проект из проверенных модулей и материалов. Сверка оригиналов учебников остаётся открытой.",
        "Проверить действия в Chrome и сохранить новую версию локально",
    ]
    if r["mode"] == "Assistant" or risky(r["task"]):
        await c.confirm()
    src, settings, history, base = prepared(c, r)
    if base:
        r["workspace_base"] = base["id"]
        change = r.get("edit_request") or r.get("revision", "")
        if r.get("answers"):
            change = r["answers"][-1][1]
        try:
            settings = update_config(settings, change)
        except ValueError as exc:
            if r.get("answers") and r.get("answers")[-1][0] == str(exc):
                r["result"] = (
                    "Не удалось применить правку. Сохранил требование и предыдущие файлы без изменений."
                )
                return c.finish("Нужна доработка")
            return await c.ask(str(exc), agent=5)
        if settings == base["workspace"]["settings"]:
            return await c.ask(
                "В этой версии уже выбраны такие настройки. Какое изменение нужно внести?",
                agent=3,
            )
    if settings.get("layout") == "reader" and "reader/main.html" not in src:
        # Older archives predate the reader skin. Leave every previous file intact.
        src.update({k: v for k, v in source_files().items() if k.startswith("reader/")})
    current_sources = course_data(src)
    records = dict(REFERENCE)

    async def lead():
        return " · ".join(r["plan"])

    await c.call(0, "Ставит задачу по сохранённой мысли", None, None, tool=lead)

    async def prep(i):
        async def do():
            if i == 1:
                rows = await c.library.for_job(r,"school",network=c.engines is not None)
                records["sources"] = rows
                return " ".join(x.get("summary","") for x in rows) + " " + REFERENCE["materials"]
            rows = course_data(src)
            return f"{len(rows)} тем. {sum(len(x['practice']) for x in rows)} заданий. Все источники, аудиофайлы, планы и презентации в комплекте."

        return await c.call(
            i,
            ["", "Сверяет сценарии с исследованием", "Проверяет материалы и ключи"][i],
            None,
            None,
            tool=do,
            sources=(0,),
        )

    await c.team(prep, [1, 2], parallel)
    program = next((v["data"] for v in records.get("sources", [])
                    if v["key"]=="edsoo" and v["available"]), {})
    for row in current_sources:
        if row["id"][0] in program:
            row["program"] = program[row["id"][0]]

    author_model = None
    async def author(i):
        title = (
            "Выбирает палитру и плотность карточек"
            if i == 3
            else "Выбирает урок для быстрого старта"
        )
        if base:

            async def retained():
                return (
                    (settings["color"] + " · " + settings["width"])
                    if i == 3
                    else (settings["headline"] + " · " + settings["label"])
                )

            return await c.call(
                i,
                "Учитывает правки и предыдущие решения",
                None,
                None,
                tool=retained,
                sources=(1, 2),
            )
        context = (
            "Разрабатываем сайт материалов для учителя начальной школы. "
            + r["task"][:1500]
        )
        if i == 3:
            shape = schema(color=list(MODES), width=["обычная", "компактная"])
            prompt = " Выбери спокойный основной цвет с контрастными ссылками. Обычная плотность подходит для первого просмотра."
        else:
            shape = schema(
                pick=[x["id"] for x in current_sources],
                label=[
                    "Открыть пример урока",
                    "Посмотреть первый урок",
                    "Начать с примера",
                ],
            )
            prompt = " Выбери доступный вводный урок и подпись кнопки. " + ", ".join(
                x["id"] + " " + x["title"] for x in current_sources
            )
        answer = await c.call(
            i,
            title,
            "Верни только JSON по заданной схеме.",
            context + prompt,
            shape,
            300,
            sources=(1, 2),
            engine=author_model,
        )
        if (
            not isinstance(answer, dict)
            or set(answer) != set(shape["properties"])
            or any(answer[k] not in d["enum"] for k, d in shape["properties"].items())
        ):
            raise ValueError("Решение не прошло проверку.")
        settings.update(answer)

    if not base:
        defaults = dict(settings)
        try:
            session = c.engines.specialist(NEMO) if c.engines else nullcontext()
            async with session as author_model:
                await c.team(author, [3, 4], parallel and not author_model)
        except (
            ValueError,
            TypeError,
            aiohttp.ClientError,
            TimeoutError,
            ExceptionGroup,
        ) as exc:
            settings = defaults
            c.event(
                0,
                "Решение локальной модели недоступно. Используем проверенные настройки оформления.",
            )
            r["model_fallback"] = type(exc).__name__
            r["total"] = r["done"] + 3
    else:
        await c.team(author, [3, 4], parallel)
    history.append(
        {
            "version": r["id"],
            "instruction": r.get("revision", r["task"]),
            "settings": settings,
            "answers": r.get("answers", []),
        }
    )
    folder = c.output
    folder.mkdir(exist_ok=True, parents=True)
    file = folder / (r["id"] + ".html")
    archive = file.with_suffix(".zip")

    async def assemble():
        page, raw = await asyncio.to_thread(
            pack, src, settings, current_sources, history, records
        )
        for dest, contents in ((file, page), (archive, raw)):
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            if tmp.is_symlink():
                raise ValueError("Файл временной сборки уже существует.")
            tmp.write_bytes(contents)
            tmp.replace(dest)
        return f"Создал сайт и архив исходников. Версия {len(history)}. Файлов в исходниках {len(src)}."

    await c.call(
        5,
        "Собирает автономную версию и исходники",
        None,
        None,
        tool=assemble,
        sources=(3, 4),
    )
    report = []

    def on_step(line):
        item = json.loads(line)
        report.append(item["msg"])
        r["agents"][6]["text"] = "\n".join(report)
        record_view(r, item, len(report))

    async def browser():
        report.clear()
        await run_worker(
            "node",
            ROOT / "workspace_check.cjs",
            file,
            timeout=30,
            payload=serial(settings),
            on_step=on_step,
        )

        return "\n".join(report)

    try:
        await c.call(
            6, "Проверяет действия в Chrome", None, None, tool=browser, sources=(5,)
        )
    except (RuntimeError, TimeoutError, OSError) as exc:
        r["result"] = (
            "Браузерная проверка не завершена. Рабочая версия сохранена отдельно. "
            + str(exc)[:155]
        )
        return c.finish("Нужна доработка")

    async def verify():
        with zipfile.ZipFile(archive) as z:
            if (
                z.testzip() is not None
                or z.read("index.html") != file.read_bytes()
                or json.loads(z.read("settings.json")) != settings
            ):
                raise ValueError("Исходники не соответствуют результату.")
        if len(report) != 3 or not all(
            token in line
            for token, line in zip(["Главная", "практика", "390"], report, strict=True)
        ):
            raise ValueError("Не хватает браузерных проверок.")
        return (
            "Сверены сайт, архив, мобильный и настольный сценарии. "
            + REFERENCE["materials"]
            + await c.visual_note(7)
        )

    await c.call(
        7, "Сверяет комплект с заданием", None, None, tool=verify, sources=(2, 6)
    )
    r["workspace"] = {
        "type": "teaching",
        "changes": history,
        "settings": settings,
        "archive_hash": sha(archive.read_bytes()),
        "files": len(src),
        "version": len(history),
    }
    r["artifact"] = file.name
    r["source_hash"] = sha(file.read_bytes())
    r["result"] = (
        "Сайт работает на этом Mac. 16 тем, задания, озвучка, план и PowerPoint. "
        + REFERENCE["materials"]
        + " Изменения продолжают ту же ветку."
    )
    c.finish("Черновик")
