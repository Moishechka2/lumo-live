"""Film the visible controls of a verified Lumo project, offline, with macOS narration."""

import asyncio
import json
import re
import tempfile
import wave
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from movie import FF
from edit_bundle import make_bundle
from projects import verify_base,section_count
from reel import VERTICAL, class_demo, portrait
from skills import profile
from studio import risky
from web_workspace import ROOT, serial, sha, verify_saved
from workbench import package, restore, verify_model
from worker_process import run_worker

TITLES = {"Тихий сад": "garden", "Монтажная": "director"}
TOUR = re.compile(
    r"(?i)^(?:сними|создай|сделай|смонтируй|запиши)\s+(?:(?:короткий|вертикальный)\s+)*(?:(?:видео\s*)?обзор|рил[сз]|reels?)\s+(?:(?:о|про|для)\s+)?(?:проект[еа]?|сайт[еа]?|приложени[ияе])\b"
)
SAMPLE = re.compile(r'(?i)^открой (?:проект|пример) [«"]([^»"]{1,100})[»"][.! ]*$')
RATE = 44100


def sample(task):
    head = task.split("\n")[0]
    m = SAMPLE.fullmatch(head)
    if m:
        return next(
            (v for k, v in TITLES.items() if k.casefold() == m[1].casefold()), None
        )


def item(name, label, at, value="", caption="", kind="control"):
    return dict(kind=kind, name=name, label=label, value=value, at=at, caption=caption)


def garden_scenes():
    return [
        dict(
            title="Выбор растения",
            voice="В «Тихом саду» растения можно выбрать по освещению. Откроем каталог и посмотрим, как ухаживать за монстерой.",
            steps=[
                item("catalog", "Открываю каталог", 1.45),
                item("plant", "Выбираю монстеру", 4.5, "0"),
            ],
        ),
        dict(
            title="Корзина",
            voice="Добавим растение в корзину. Доставка стоит триста пятьдесят рублей. Берём второе растение, и доставка становится бесплатной.",
            steps=[
                item("add", "Добавляю растение", 0.2, "0"),
                item("cart", "Открываю корзину", 2.4),
                item("inc", "Увеличиваю количество", 6.3, "0"),
            ],
        ),
        dict(
            title="Черновик",
            voice="Проверим сумму и сохраним заказ как черновик. Он останется в этом браузере. Деньги не списываются.",
            steps=[
                item("review", "Смотрю итог заказа", 0.35),
                item("save", "Сохраняю черновик", 3.3),
            ],
        ),
    ]


def school_scenes(settings):
    def act(n, label, at, val=""):
        return item(n, label, at, val, kind="lesson")

    return [
        dict(
            title="Каталог",
            voice="Сначала выбираем класс и тему. Для каждого урока есть презентация и материалы для печати.",
            steps=[act("lesson", "Открываю урок", 3.1)],
        ),
        dict(
            title="Урок",
            voice="Откроем показ. Каждый шаг занимает свой экран, а внизу можно включить озвучку.",
            steps=[
                act("play", "Начинаю показ", 0.2),
                act("next", "Перехожу к следующему слайду", 3.6),
            ],
        ),
        dict(
            title="Задание",
            voice="В режиме тренировки ученик сразу видит новое задание. Ответ можно проверить прямо в уроке.",
            steps=[
                act("practice", "Открываю тренировку", 0.2),
                act("answer", "Ввожу ответ", 2.4, settings["answer"]),
                act("check", "Проверяю ответ", 5.2),
            ],
        ),
    ]


def plan_for(design):
    if design["title"] == "Тихий сад" and all(
        x in design["code"] for x in ("'plant'", "'inc'", "'save'", "'review'")
    ):
        return garden_scenes()
    return [
        dict(
            title="Проект",
            voice=design["title"] + ". " + design["summary"][:170],
            steps=[],
        ),
        dict(
            title="Действие",
            voice="Откроем следующий экран. " + design["after"][:100] + ".",
            steps=[
                item(
                    design["action"],
                    "Перехожу к следующему экрану",
                    0.3,
                    design["value"],
                )
            ],
        ),
    ]


def page_story(data):
    """Narrate actual page copy, not replacement facts. Include one real action per section."""
    def excerpt(raw, fallback):
        text = " ".join(raw.split())
        text = re.sub(r"https?://\S+", "", text).strip()
        if not text:
            return fallback
        if len(text)>152:
            sentences = re.split(r"(?<=[.!?])\s+",text)
            if len(sentences[0])>152:
                return fallback
            text = sentences[0]
        return text if text[-1] in ".!?" else text+"."
    count = section_count(data)
    if data.get("layout")!="страницы" or not 1<=count<=8:
        raise ValueError("Для съёмки этого сайта нужны отдельные страницы.")
    scenes=[dict(title="На главной",voice=excerpt(data["lead"],"Откроем содержание сайта."),steps=[])]
    for i in range(1,min(4,count)+1):
        header=data[f"heading{i}"]
        action=item("section" if i==1 else "next","Открываю «"+header+"»",.12,str(i),kind="page")
        scenes.append(dict(title=header if len(header)<=27 else f"Раздел {i}",
                           voice=excerpt(data[f"body{i}"],f"Посмотрим раздел «{header}»."),
                           steps=[action]))
    return scenes


def source(c, r):
    key = r.get("film_base")
    if not key and r.get("parent"):
        prev = next(c.lineage(r["parent"]), {})
        key = prev.get("film_base")
    name = ""
    if not key:
        m = re.search(r'[«"]([^»"]{1,140})[»"]', r["task"])
        name = (m[1] if m else "").strip()
        if r.get("answers"):
            name = r["answers"][-1][-1].strip(' «»"')
        if not name:
            raise ValueError(
                "Какой проект записать? Напиши название, например «Тихий сад»."
            )
        rows = []
        for (raw,) in c.db.execute(
            """SELECT body FROM runs WHERE json_extract(body,'$.artifact') IS NOT NULL
            AND (json_extract(body,'$.workspace') IS NOT NULL OR
            (json_extract(body,'$.kind')='site' AND json_extract(body,'$.project.layout')='страницы'))
            ORDER BY stamp DESC"""
        ):
            found = json.loads(raw)
            w = found.get("workspace") or found["project"]
            title = w.get("title") or w.get("settings", {}).get("brand", "")
            if title.casefold() == name.casefold() or (
                len(name) >= 8 and found["id"].startswith(name.lower())
            ):
                rows.append(found)
        groups = set()
        for x in rows:
            if x.get("workspace"):
                base=x["workspace"]["changes"][0]
                groups.add(("workspace",base.get("id") or base.get("version") or x["id"]))
            else:
                group=x["id"]
                for parent in c.lineage(x["id"]):
                    group=parent["id"]
                groups.add(("site",group))
        if len(groups) > 1:
            raise ValueError(
                "Нашёл разные проекты. Напиши первые восемь знаков нужной версии. "
                + ", ".join(z["id"][:8] for z in rows[:6])
            )
        if rows:
            key = rows[0]["id"]
        else:
            demo = next(
                (v for k, v in TITLES.items() if k.casefold() == name.casefold()), None
            )
            if not demo:
                raise ValueError(
                    "Не нашёл такой проект. Как называется сохранённый сайт или приложение?"
                )
            key = "sample-" + demo
    if key.startswith("sample-") and key[7:] in TITLES.values():
        design = verify_model(
            json.loads((ROOT / "exhibits" / (key[7:] + ".json")).read_text())
        )
        page, _ = package(design, "0" * 32, [])
        return key, design["title"], "interactive", page, plan_for(design)
    row = next(c.lineage(key), None)
    if row and row.get("kind")=="site" and row.get("project") and row.get("state") in ("Готово","Макет готов"):
        verify_base(c.output,row)
        path=c.output/(key+".html")
        page=path.read_bytes()
        if sha(page)!=row["source_hash"]:
            raise ValueError("Страница изменилась во время подготовки записи.")
        return key,row["project"]["title"],"pages",page,page_story(row["project"])
    if not row or not row.get("workspace"):
        raise ValueError("Версия недоступна. Как называется другой проект?")
    verify_saved(c.output, row)
    page = (c.output / (row["id"] + ".html")).read_bytes()
    if row["workspace"]["type"] == "interactive":
        design, _ = restore(c.output, row)
        return key, design["title"], "interactive", page, plan_for(design)
    if (
        row["workspace"]["type"] == "teaching"
        and row["workspace"]["settings"].get("layout") == "reader"
    ):
        from web_workspace import previous_files, course_data

        src, settings = previous_files(c.output, row)
        rows = course_data(src)
        if settings["order"] == "предмет":
            rows.sort(key=lambda x: (x["subject"], x["grade"]))
        if settings["order"] == "алфавит":
            rows.sort(key=lambda x: x["title"])
        selected = [
            x
            for x in rows
            if settings["grade"] == "все" or str(x["grade"]) == str(settings["grade"])
        ]
        lesson = next((x for x in selected if x["id"] == settings["pick"]), selected[0])
        return (
            key,
            settings["brand"],
            "school",
            page,
            class_demo(r["task"],lesson)
            if VERTICAL.search(r["task"]) and b"lessonBook.controls" in src.get("reader/lesson.js",b"")
            else school_scenes({"answer": str(lesson["practice"][0]["answer"])}),
        )
    raise ValueError(
        "Для уроков выбери проект в оформлении «Урок рядом». Как называется нужная версия?"
    )


def voice_text(text):
    """Keep written captions intact. Milena reads some quotation marks out loud."""
    text = text.translate(str.maketrans("", "", '«»„“”"\\'))
    text = re.sub(r"[\[\]{}]", " ", text)

    def price(m):
        prefix,raw,unit = m.groups()
        n = int(re.sub(r"\s+", "",raw))
        if not 1<=n<1000000:
            return m[0]
        terms = []
        thousands,rest=divmod(n,1000)
        for value,group in ((thousands,True),(rest,False)):
            if not value:
                continue
            hundreds,lower=divmod(value,100)
            if hundreds:
                terms.append("сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split()[hundreds-1])
            tens,ones=divmod(lower,10)
            if tens==1:
                terms.append("десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split()[ones])
            else:
                if tens:
                    terms.append("двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split()[tens-2])
                if ones:
                    words="один два три четыре пять шесть семь восемь девять".split()
                    if group:
                        words[:2]=["одну","две"]
                    terms.append(words[ones-1])
            if group:
                terms.append("тысяч" if tens==1 else "тысячу" if ones==1 else "тысячи" if ones in (2,3,4) else "тысяч")
        terms.append("рублей" if 11<=n%100<=14 else "рубль" if n%10==1 else "рубля" if n%10 in (2,3,4) else "рублей")
        return prefix+" "+" ".join(terms)
    text = re.sub(r"(?i)\b(за|по)\s+(\d{1,3}[ \u00a0\u202f]\d{3}|\d{1,6})\s*(руб(?:ль|ля|лей)?\b|₽)",price,text)
    return " ".join(text.split())


async def voices(folder, scenes, speed):
    for n, scene in enumerate(scenes):
        spoken=voice_text(scene["voice"])
        if not spoken:
            raise ValueError("Добавьте текст для озвучки.")
        await run_worker(
            "/usr/bin/say",
            "-v",
            "Milena",
            "-r",
            str(speed),
            "-o",
            folder / f"{n}.aiff",
            "--",
            spoken,
            timeout=20,
        )
        await run_worker(
            FF,
            "-v",
            "error",
            "-y",
            "-i",
            folder / f"{n}.aiff",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-f",
            "s16le",
            folder / f"{n}.pcm",
            timeout=12,
        )
        seconds = (folder / f"{n}.pcm").stat().st_size / 2 / RATE
        if seconds < 0.1:
            raise ValueError("Нет озвучки. Проверьте голос Milena.")
        scene["duration"] = round(
            max(
                seconds + 1.10,
                max((s["at"] + 2.3 for s in scene["steps"]), default=3.0),
            ),
            2,
        )
    return "Голос Milena · " + str(len(scenes)) + " фрагмента"


def label(draw, xy, text, font, color, width, leading=7):
    line = ""
    y = xy[1]
    for word in text.split() + [""]:
        candidate = (line + " " + word).strip()
        if line and (not word or draw.textlength(candidate, font=font) > width):
            draw.text((xy[0], y), line, font=font, fill=color)
            y += font.size + leading
            line = word
        else:
            line = candidate
    return y


def graphics(folder, title, scenes, frames, end):
    fonts = Path("/System/Library/Fonts/Supplemental")

    def font(name, size):
        return ImageFont.truetype(str(fonts / (name + ".ttf")), size)

    heading = font("Georgia Bold", 32)
    strong = font("Arial Bold", 20)
    text = font("Arial", 21)
    micro = font("Arial Bold", 15)
    ink = "#e8f1e8"
    muted = "#a3b8ad"
    accent = "#f4c77c"
    start = max(frames[0]["start"] - 0.06, 0)
    concat = ["ffconcat version 1.0"]
    pcm = bytearray(int((end - start + 1) * RATE) * 2)
    for n, (scene, frame) in enumerate(zip(scenes, frames, strict=True)):
        audio = (folder / f"{n}.pcm").read_bytes()
        offset = int((frame["start"] - start + 0.35) * RATE) * 2
        pcm[offset : offset + len(audio)] = audio
        img = Image.new("RGB", (1600, 900), "#112d29")
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((20, 46, 1307, 853), radius=4, fill="#517269")
        d.text((24, 13), "LUMO   /   LIVE", font=micro, fill=ink)
        d.text((177, 13), "ОБЗОР ПРОЕКТА", font=micro, fill=muted)
        d.text(
            (1335, 49), f"0{n + 1}     /     0{len(scenes)}", font=strong, fill=accent
        )
        for i in range(len(scenes)):
            w = 230 / len(scenes)
            d.rounded_rectangle(
                (1335 + i * w, 96, 1335 + (i + 1) * w - 7, 100),
                2,
                fill=accent if i <= n else "#3a554a",
            )
        label(d, (1335, 146), scene["title"], heading, ink, 236, 10)
        label(d, (1335, 275), scene["voice"], text, ink, 224, 10)
        d.line((1335, 703, 1567, 703), "#456157")
        label(d, (1335, 726), title, strong, ink, 228)
        d.text((1335, 824), "ЗАПИСЬ НА MAC", font=micro, fill=muted)
        d.text((24, 865), title[:65], font=micro, fill=ink)
        img.save(folder / f"frame{n}.png")
        sec = (frames[n + 1]["start"] if n + 1 < len(frames) else end) - (
            frame["start"] if n else start
        )
        concat.extend((f"file 'frame{n}.png'", f"duration {sec:.4f}"))
    concat.append(f"file 'frame{len(scenes) - 1}.png'")
    (folder / "plates.txt").write_text("\n".join(concat) + "\n")
    with wave.open(str(folder / "speech.wav"), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm)
    return start, end - start


async def edit(folder, title, scenes, out):
    log = json.loads((folder / "timing.json").read_text())
    skip, duration = await asyncio.to_thread(
        graphics, folder, title, scenes, log["frames"], log["end"]
    )
    filters = (
        f"[1:v]fps=25,format=yuv420p[matte];[0:v]setpts=PTS-STARTPTS[vid];"
        f"[matte][vid]overlay=24:50:shortest=0,fade=in:0:5,fade=out:st={duration - 0.30:.3f}:d=0.28[out]"
    )
    await run_worker(
        FF,
        "-v",
        "error",
        "-xerror",
        "-y",
        "-ss",
        str(skip),
        "-i",
        "capture.webm",
        "-f",
        "concat",
        "-safe",
        "1",
        "-i",
        "plates.txt",
        "-i",
        "speech.wav",
        "-filter_complex",
        filters,
        "-map",
        "[out]",
        "-map",
        "2:a",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-threads",
        "4",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-af",
        "highpass=f=75,dynaudnorm=f=100:g=7:m=6",
        "-movflags",
        "+faststart",
        str(out.resolve()),
        cwd=folder,
        timeout=140,
    )
    log["skip"]=skip
    return round(duration, 1), log


def adjust(scenes, speed, request):
    if re.fullmatch(
        r"(?i)(?:чуть |сделай |говори |озвучь )*(?:медленнее|помедленнее)[.! ]*",
        request,
    ):
        return max(speed - 18, 126)
    if re.fullmatch(
        r"(?i)(?:чуть |сделай |говори |озвучь )*(?:быстрее|побыстрее)[.! ]*", request
    ):
        return min(speed + 18, 212)
    match = re.fullmatch(
        r"(?is)(?:голос|текст|озвучка|сцена|фраза|глава)\s*([1-9])\s*[:—-]\s*(.{3,220})",
        request.strip(),
    )
    if not match or int(match[1]) > len(scenes):
        raise ValueError(
            "Какую фразу заменить? Напиши, например, «Сцена 1 — Откроем каталог» или «говори быстрее»."
        )
    scenes[int(match[1]) - 1]["voice"] = match[2].strip(' «»"')
    return speed


async def film(c, parallel):
    r = c.r
    roles = [
        "Координатор",
        "Сценарист",
        "Диктор",
        "Оператор",
        "Браузер",
        "Видеомонтажёр",
        "Проверяющий",
    ]
    r.update(
        kind="video",
        total=len(roles),
        agents=[
            dict(**profile(a), active=False, status="Ожидание", text="") for a in roles
        ],
    )
    try:
        key, title, engine, page, scenes = source(c, r)
    except ValueError as exc:
        return await c.ask(str(exc), agent=0)
    r["film_base"] = key
    r["film_input"] = sha(page)
    old = next(c.lineage(r["parent"]), {}) if r.get("parent") else {}
    vertical = old.get("portrait",bool(VERTICAL.search(r["task"])))
    size = "1080 × 1920" if vertical else "1600 × 900"
    speed = old.get("voice_rate", 184 if vertical else 166)
    if old.get("script"):
        scenes = old["script"]
        try:
            speed = adjust(
                scenes,
                speed,
                r["answers"][-1][1] if r.get("answers") else r.get("revision", ""),
            )
        except ValueError as exc:
            reason=r.get("return_note")
            return await c.ask(("Причина возврата — "+reason+". " if reason else "")+str(exc), agent=1)
    r.update(
        script=scenes,
        portrait=vertical,
        voice_rate=speed,
        plan=[
            "Записать в отдельном браузере проект «" + title + "»",
            "Озвучить сценарий голосом Milena и смонтировать MP4 на Mac без публикации · "+size,
        ],
    )
    r["plan"].append("Сохранить раскадровку, исходный видеоряд, текст, субтитры и голос для монтажа.")
    if r["mode"] == "Assistant" or risky(r.get("revision") or r["task"]):
        await c.confirm()
    c.output.mkdir(exist_ok=True, parents=True)
    file = c.output / (r["id"] + ".mp4")

    async def direct():
        return " · ".join(r["plan"])

    async def script():
        return "\n".join(f"{i + 1}. " + x["voice"] for i, x in enumerate(scenes))

    await c.call(0, "Выбирает сохранённую версию проекта", None, None, tool=direct)
    await c.call(
        1,
        "Собирает сценарий по действиям на экране",
        None,
        None,
        tool=script,
        sources=(0,),
    )
    with tempfile.TemporaryDirectory(prefix="lumo-video-") as tmp:
        folder = Path(tmp)

        async def prep(i):
            async def act():
                if i == 2:
                    return await voices(folder, scenes, speed)
                (folder / "screen.html").write_bytes(page)
                return "Подготовил отдельную копию проекта для записи. " + ("Вертикальный кадр." if vertical else "Кадр 1280 × 800.")

            await c.call(
                i,
                "Записывает озвучку на Mac"
                if i == 2
                else "Готовит кадр и изолирует копию",
                None,
                None,
                tool=act,
                sources=(1,),
            )

        await c.team(prep, [2, 3], parallel)

        def step(line):
            data = json.loads(line)
            r["agents"][4]["text"] = data["msg"]
            c.event(4, data["msg"])

        async def shoot():
            await run_worker(
                "node",
                ROOT / "tour_record.cjs",
                folder,
                payload=serial(dict(engine=engine, scenes=scenes,portrait=vertical)),
                timeout=160,
                on_step=step,
            )
            return "Записано глав · " + str(len(scenes))

        async def montage():
            montage_method = portrait if vertical else edit
            duration, timeline = await montage_method(folder, title, scenes, folder / "film.mp4")
            r["film_timeline"] = timeline
            r["duration"] = duration
            return f"{size} · голос и запись экрана · {duration} с"

        async def inspect():
            tmpfile = folder / "film.mp4"
            if not tmpfile.is_file() or tmpfile.stat().st_size < 10000:
                raise ValueError("Не удалось собрать видео.")
            review_hash = sha(tmpfile.read_bytes())
            await run_worker(
                FF,
                "-v",
                "error",
                "-xerror",
                "-i",
                tmpfile,
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-f",
                "null",
                "-",
                timeout=35,
            )
            r["decoded"]=dict(video=True,audio=True,sha256=review_hash)
            return "Действия записаны. Видео и звук декодированы. Качество ещё не оценено."

        try:
            await c.call(
                4,
                "Записывает действия и переходы в Chrome",
                None,
                None,
                tool=shoot,
                sources=(2, 3),
            )
            await c.call(
                5,
                "Совмещает голос, видео и названия глав",
                None,
                None,
                tool=montage,
                sources=(2, 4),
            )
            await c.call(
                6, "Проверяет декодирование экспорта", None, None, tool=inspect, sources=(5,)
            )
            async def handoff():
                r["edit_pack"]=await make_bundle(folder,title,scenes,r["film_timeline"],vertical,file)
                return "Проверен архив для монтажа. Сцен · "+str(len(scenes))
            r["total"]+=1
            await c.call(5,"Готовит дорожки и раскадровку",None,None,tool=handoff,sources=(6,))
        except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
            r["result"] = "Не удалось завершить ролик. " + (
                str(exc.args[-1])[:185] if exc.args else "Истекло время записи."
            )
            c.event(5, r["result"])
            return c.finish("Нужна доработка")
        result = (folder / "film.mp4").read_bytes()
        dest = file.with_suffix(".mp4.tmp")
        if dest.is_symlink():
            raise ValueError("Неверный файл ролика.")
        dest.write_bytes(result)
        dest.replace(file)
        r.update(
            artifact=file.name,
            source_hash=sha(result),
            result=("Рилс «" if vertical else "Обзор «")
            + title
            + "». MP4 · " + size + " · "
            + str(r["duration"])
            + " с · озвучка Milena.\n"
            + await script(),
        )
        c.finish("Готово")
