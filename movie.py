"""Small local film crew. The versioned storyboard is the source of truth for edits."""

from chief import fingerprint
import math
import re
import subprocess
import tempfile
import wave
from pathlib import Path

from motion_cards import FF, FPS, render
from office import schema
from studio import risky
from worker_process import run_worker
from workforce import CORE

PALETTES = {
    "paper": "Бумага",
    "ocean": "Океан",
    "forest": "Лес",
    "dusk": "Сумерки",
    "studio": "Студия",
}
CLUES = {
    "paper": "бумаг|книг|светл|рисунк|страниц|paper",
    "ocean": "мор[еяскю]|океан|волн|вод[аыуе]|голуб|син[еия]|ocean",
    "forest": "лес[ауеон]?\\b|трав|птиц|дерев|зелен|природ|forest",
    "dusk": "вечер|ноч|сумерк|космо|звезд|закат|фиолет|dusk",
    "studio": "студи|технолог|черн|графит|studio",
}
FRAME = re.compile(
    r"(?im)^[ \t]*(?:сцена|сцену|кадр|титр)\s*№?\s*(\d{1,2})\s*[:—–=-][ \t]*([^\n]*)$"
)
BASE = {
    "Координатор",
    "Дизайнер",
    "Сценарист",
    "Диктор",
    "Видеомонтажёр",
    "Проверяющий",
}


def options_for(task, addressed=()):
    opts = {
        "style": "studio",
        "voice": "Диктор" in addressed,
        "horizontal": False,
        "seconds": None,
        "speed": 165,
        "count": 3,
    }
    task = re.sub(r"(?im)^(?:правка|уточнение):[ \t]*", "", task)
    for line in FRAME.sub("", task).lower().replace("ё", "е").splitlines():
        explicit = re.search(r"(?:стиль|палитра|в стиле)\s*[:—-]?\s*(.+)", line)
        where = explicit[1] if explicit else line
        for key, p in CLUES.items():
            if re.search(r"\b(?:" + p + ")", where):
                opts["style"] = key
                break
        for hit in re.finditer(
            r"\b(без\s+|убери\s+|отключи\s+|не\s+)?(озвуч\w*|голос\w*|диктор\w*|звука|звук|немой|молча)\b",
            line,
        ):
            opts["voice"] = not hit[1] and hit[2] not in ("немой", "молча")
        for hit in re.finditer(
            r"\b(горизонталь\w*|вертикаль\w*|16\s*:\s*9|9\s*:\s*16)\b", line
        ):
            opts["horizontal"] = hit[1].startswith(("гор", "16"))
        for hit in re.finditer(r"\b(\d{1,5})(?:[,.](\d{1,2}))?\s*с(?:ек\w*)?\b", line):
            opts["seconds"] = float(hit[1] + "." + (hit[2] or "0"))
        if re.search(
            r"авто(?:матическ\w*)?\s*(?:длительн|время)|без ограничен|по голосу", line
        ):
            opts["seconds"] = None
        if re.search(r"быстр|ускор", line):
            opts["speed"] = 195
        if re.search(r"медлен|замедл", line):
            opts["speed"] = 140
        if m := re.search(
            r"\b(\d{1,4})\s+(?:сцен[ыау]?|титр(?:ов|а)?|кадр(?:ов|а)?)\b", line
        ):
            opts["count"] = int(m[1])
    return opts


def _crew(expert, addressed, voice):
    supporting = [v for v in [*addressed, expert] if v and v not in CORE | BASE]
    return [
        "Координатор",
        *dict.fromkeys(supporting),
        "Дизайнер",
        "Сценарист",
        *(["Диктор"] if voice else []),
        "Видеомонтажёр",
        "Проверяющий",
    ]


def roles_for(office, task, addressed=(), *, settings=None):
    opts = settings or options_for(task, addressed)
    try:
        if 1 <= opts["count"] <= 8 and _direct(task, [], opts["count"]):
            return _crew("", [], opts["voice"])
    except ValueError:
        return ["Координатор"]
    expert, _ = office.specialist(task, "", "preview", preview=True)
    return _crew(
        expert.role if expert else "",
        addressed,
        opts["voice"],
    )


def _timed(lines, opts, minimums=None):
    frames = (
        [math.ceil(v * FPS) for v in minimums]
        if minimums
        else [int(1.5 * FPS)] * len(lines)
    )
    if max(frames) > 18 * FPS:
        raise ValueError(
            "Одна из реплик звучит дольше 18 секунд. Сократите её в правке сцены."
        )
    if opts["seconds"] is not None:
        target = round(opts["seconds"] * FPS)
        if not sum(frames) <= target <= len(lines) * 18 * FPS:
            short = math.ceil(sum(frames) / FPS)
            raise ValueError(
                f"В ролик помещается {len(lines)} сцен при длительности от {short} до {len(lines) * 18} с. Укажите длительность в секундах или «Авто время»."
            )
        # Give the shortest scene each spare frame, keeping longer speech intact.
        for _ in range(target - sum(frames)):
            frames[frames.index(min(frames))] += 1
    elif minimums is None:
        frames = [max(3 * FPS, round(len(v) / 14 * FPS)) for v in lines]
    return [
        {"text": line, "duration": duration / FPS}
        for line, duration in zip(lines, frames)
    ]


async def _narrate(folder, lines, opts):
    from screen_movie import RATE, voices

    raw = [{"voice": v, "steps": []} for v in lines]
    await voices(folder, raw, opts["speed"])
    scenes = _timed(lines, opts, [v["duration"] for v in raw])
    with wave.open(str(folder / "speech.wav"), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        pos = 0
        for n, scene in enumerate(scenes):
            pcm = (folder / f"{n}.pcm").read_bytes()
            pos += round(scene["duration"] * FPS)
            size = round(pos * RATE / FPS) - w.getnframes()
            pause = round(RATE * 0.35)
            tail = size - pause - len(pcm) // 2
            if tail < 0:
                raise ValueError(
                    "Нужно больше времени для озвучки. Напишите «Авто время»."
                )
            w.writeframes(b"\0\0" * pause + pcm + b"\0\0" * tail)
    return scenes


# A scene interval or a cue is not a request to shorten the whole film.
_CLOCK = r"\d{1,3}:[0-5]\d(?:[.,]\d{1,2})?"
_SECOND = r"\d{1,3}(?:[.,]\d{1,2})?"
_RANGE = re.compile(
    rf"(?<![\d:])(?:({_CLOCK})[ \t]*[-–—][ \t]*({_CLOCK})(?:[ \t]*с(?:ек\w*)?)?"
    rf"|({_SECOND})[ \t]*[-–—][ \t]*({_SECOND})[ \t]*с(?:ек\w*)?)\b",re.I)
_CUE = re.compile(r"\b(?:на|в|после|до|с|от)\s+(\d{1,3}(?:[.,]\d{1,2})?)\s*с(?:ек\w*)?\b",re.I)

def _duration_text(text):
    text=_RANGE.sub(" ",text)
    def cue(m):
        before=text[max(0,m.start()-38):m.start()]
        if re.search(r"(?:сократи\w*|укороти\w*|продли\w*|увелич\w*|длительност\w*|ролик|видео|хронометраж)\s*$",before,re.I):
            return m[0]
        return " "
    return _CUE.sub(cue,text)

def _seconds(value):
    minute,_,second=value.replace(",",".").rpartition(":")
    return int(minute or 0)*60+float(second)


def cue_label(cue):
    return f'{cue["start"]:g}–{cue["end"]:g} с · {cue["goal"]}'


_EDIT_CUE=re.compile(
    r"(?i)^(отмени|убери|перенеси)\s+замечание\b")


def cue_command(line):
    """Recognize a complete command or the review dialog's prefilled timestamp."""
    text=re.sub(r"(?i)^\s*(?:(?:правка|уточнение):\s*)?","",line).rstrip(" .!\t")
    prefix=_RANGE.match(text)
    if prefix:
        text=text[prefix.end():].lstrip(" ·:—–\t")
    command=_EDIT_CUE.match(text)
    if not command:return None
    rest=text[command.end():].strip()
    if prefix:
        rest=prefix[0]+" "+rest
    else:
        rest=re.sub(r"(?i)^(?:с|на|для)\s+","",rest)
    return command[1].casefold(),rest.strip()


def _bounds(match):
    return tuple(_seconds(x) for x in match.groups() if x is not None)


def edit_cue(cues,verb,text):
    """Apply a whole-line edit to an existing interval. Never overwrite another goal."""
    move=verb=="перенеси"
    parts=[_RANGE.fullmatch(p) for p in re.split(r"\s+на\s+",text,flags=re.I)]
    if len(parts)!=(2 if move else 1) or not all(parts):
        raise ValueError("Отдельной строкой напишите «Перенеси замечание 1–2 с на 2–3 с» или «Отмени замечание 1–2 с».")
    old=_bounds(parts[0])
    if old not in cues:
        raise ValueError(f"Замечание для {old[0]:g}–{old[1]:g} с не найдено. Проверьте обе границы.")
    if move:
        new=_bounds(parts[1])
        if new[1]<=new[0]:
            raise ValueError("Конец нового интервала должен быть позже начала.")
        if new==old:return
        if new in cues:
            raise ValueError("Для нового интервала уже есть замечание. Сначала перенесите или отмените его.")
        cues[new]=cues[old]
    del cues[old]


def scene_checks(parent,seconds):
    """Keep instructions in version order. Measurements belong only to their own file."""
    from scene_request import action as action_request
    task=parent["task"]
    note=parent.get("owner_return","")
    snapshot=parent.get("external_video",{}).get("checks") or parent.get("wan_checks")
    previous=snapshot or parent.get("video_feedback") or {}
    # A previous export already resolved its task. Replaying the original after
    # that snapshot would silently undo the owner's edits at matching intervals.
    revision=parent.get("revision","")
    inherited=parent.get("return_note","")
    if inherited and (revision==inherited or revision.startswith(inherited+"\n")):
        # The editor prefills the return note, which has already been applied.
        revision=revision[len(inherited):].strip()
    sources=[] if snapshot else [revision] if previous else [task,inherited]
    sources.append(note)
    action=previous.get("action",action_request(task))
    for source in sources:
        if re.search(r"аниме[- ]?(?:видео|ролик)|анимаци\w* (?:персонажей|героев)|движени\w* (?:героев|персонажей)|видеоряд с движением",source,re.I):
            action=True
        if re.search(r"без (?:анимации|движения)|(?:оставь|сделай) (?:только титры|статичн)",source,re.I):
            action=False
    cues={}
    error=previous.get("error","") if not revision else ""
    def add(a,b,text):
        goal=text.strip(" ·:.—–\t")
        if goal:
            cues[a,b]=goal
    for v in previous.get("cues",[]):
        add(v["start"],v["end"],v["goal"])
    for source in sources:
        for line in source.splitlines():
            if command:=cue_command(line):
                try:
                    edit_cue(cues,*command)
                except ValueError as exc:
                    # Preserve the last usable cues for a correction or a retry.
                    error=error or str(exc)
                continue
            matches=list(_RANGE.finditer(line))
            for i,m in enumerate(matches):
                a,b=_bounds(m)
                goal=line[m.end():matches[i+1].start() if i+1<len(matches) else None]
                add(a,b,goal)
    if seconds is not None:
        if error:raise ValueError(error)
        if len(cues)>24:
            raise ValueError("Для проверки доступно до 24 интервалов. Объедините смежные замечания.")
        for a,b in cues:
            if not 0<=a<b<=seconds+.05:
                raise ValueError(f"Проверьте интервал {a:g}–{b:g} с. Длительность версии {seconds:g} с. "
                                 f"На новой строке укажите «Перенеси замечание {a:g}–{b:g} с на …» или «Отмени замечание {a:g}–{b:g} с».")
    result=dict(action=action,cues=[dict(start=a,end=b,goal=g) for (a,b),g in sorted(cues.items())])
    if error:result["error"]=error
    return result

def inspect_replacement(file, parent):
    """Decode a local MP4, retaining measured facts separately from owner approval."""
    with file.open("rb") as stream:
        if stream.read(8)[4:] != b"ftyp":
            raise ValueError("Выберите файл MP4.")
    base = [FF, "-nostdin", "-hide_banner", "-nostats", "-xerror",
            "-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0",
            "-threads", "2", "-i", file]

    def decode(*args):
        try:
            p = subprocess.run([*base, *args, "-f", "null", "-"], timeout=60,
                               capture_output=True, check=True)
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Не удалось полностью декодировать MP4 на этом Mac.") from None
        return p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")

    progress, log = decode("-map", "0:v:0", "-vf", "fps=30", "-progress", "pipe:1")
    frames = re.findall(r"(?m)^frame=(\d+)$", progress)
    size = re.search(r"Video: wrapped_avframe,.*? (\d+)x(\d+)\b", log)
    if not size or not frames or int(frames[-1]) == 0:
        raise ValueError("Нет читаемого видеоряда.")
    width, height = map(int, size.groups())
    seconds = int(frames[-1]) / 30
    has_sound = bool(re.search(r"Stream #0:\d+.*?: Audio:", log))
    audible = False
    if has_sound:
        _, volume = decode("-map", "0:a:0", "-af", "volumedetect")
        level = re.search(r"max_volume: (-?[\d.]+) dB", volume)
        audible = bool(level and float(level[1]) > -60)
    original = parent.get("external_video", {}).get("requirements")
    if not original:
        task = parent["task"]
        opts = options_for(_duration_text(task))
        declared = re.findall(r"\b(\d{2,5})\s*[xх×]\s*(\d{2,5})\b", task)
        original = dict(seconds=opts["seconds"], horizontal=opts["horizontal"],
                        pixels=list(map(int, declared[-1])) if declared else [],
                        sound=bool(parent.get("decoded", {}).get("audio") or opts["voice"]
                                   or re.search(r"\b(?:со звуками|с аудио|с озвучк)", task.casefold())))
    expected = dict(original)
    note = parent["owner_return"].casefold()
    if re.search(r"\b(?:звук|озвуч|голос|аудио|шум|прослуш)", note):
        expected["sound"] = True
    if re.search(r"\b(?:сделай|оставь|нужен ролик) без (?:звука|аудио)\b", note):
        expected["sound"] = False
    revision = options_for(_duration_text(note))
    if revision["seconds"]:
        expected["seconds"] = revision["seconds"]
    if re.search(r"16\s*:\s*9|9\s*:\s*16|горизонтальн|вертикальн", note):
        if revision["horizontal"] != original["horizontal"]:
            expected["pixels"] = []
        expected["horizontal"] = revision["horizontal"]
    if expected["seconds"] and abs(seconds - expected["seconds"]) > .05:
        raise ValueError(f"Видеоряд длится {seconds:.2f} с. Требуется {expected['seconds']:g} с.")
    sizes = re.findall(r"\b(\d{2,5})\s*[xх×]\s*(\d{2,5})\b", note)
    if sizes:
        expected["pixels"] = list(map(int, sizes[-1]))
    pixels = expected["pixels"]
    if pixels and [width, height] != pixels:
        raise ValueError(f"Требуется размер {pixels[0]} × {pixels[1]}.")
    ratio = (16,9) if expected["horizontal"] else (9,16)
    if not pixels and abs(width / height - ratio[0] / ratio[1]) > .005:
        raise ValueError(f"Размер {width} × {height}. Требуется {ratio[0]}:{ratio[1]}.")
    if expected["sound"] and not audible:
        raise ValueError("Требуется звук. Дорожка отсутствует или практически не слышна.")
    checks=scene_checks(parent,seconds)
    if .5<=seconds<=120 and (checks["action"] or checks["cues"]):
        from film_reader import analyze
        evidence=analyze(file,review=checks)
        checks.update(evidence)
        if checks["action"] and not checks["changed"]:
            raise ValueError(f"Видеомонтажёру · 0–{seconds:g} с. Все проверенные кадры одинаковы. Требуется движение героев. Проверьте рендер.")
    return dict(width=width, height=height, seconds=seconds, audio=audible, requirements=expected,checks=checks)


async def verify(file, sound=False):
    await run_worker(
        FF,
        "-v",
        "error",
        "-xerror",
        "-i",
        file,
        "-map",
        "0:v:0",
        *(["-map", "0:a:0"] if sound else []),
        "-f",
        "null",
        "-",
        timeout=24,
    )
    return "Проверены изображение и звук" if sound else "Проверено изображение"


def _direct(task, prior, count):
    # A precise edit only changes the selected lines. Free-form edits go to the writer.
    parts = re.split(r"(?im)^правка:\s*", task)
    delta = re.sub(r"(?im)^уточнение:\s*", "", parts[-1])
    matches = list(FRAME.finditer(delta))
    if prior and len(prior) == count:
        lines = prior.copy()
    else:
        lines = [""] * count
    for m in matches:
        i = int(m[1])
        if not 1 <= i <= count:
            raise ValueError(
                f"Какую сцену заменить? В этой версии их {count}. Укажите, например, «Сцена 1 — Новый заголовок»."
            )
        lines[i - 1] = m[2].strip()
    if not all(lines):
        return None
    if matches:
        return lines
    delta = delta.lower().replace("ё", "е")
    # Keep copy locked on technical edits, including a change requested by the narrator.
    if re.search(
        r"пере?пиш|перепис|добавь .*(?:смысл|сцен|текст)|замени|про | на тему|придум|измен.*текст",
        delta,
    ):
        return None
    if re.search(
        r"горизонт|вертикал|16:9|9:16|стил|палитр|озвуч|голос|звук|диктор|быстр|медлен|\d+\s*сек|авто время",
        delta,
    ):
        return lines
    return None


async def movie(c, ctx, parallel=False):
    r = c.r
    task = r["task"]
    addressed = r.get("addressed", [])
    opts = options_for(task, addressed)
    previous = next(
        (
            x["storyboard"]
            for x in c.lineage(r.get("retry_of") or r.get("parent"))
            if x.get("storyboard") and x.get("artifact")
        ),
        None,
    )
    prior = r.get("pending_lines") or (
        [v["text"] for v in previous["scenes"]] if previous else []
    )
    if "film_expert" not in r:
        expert, new = c.office.specialist(task, "", r["id"])
        r["film_expert"] = expert.role if expert else ""
        if new:
            c.event(0, "Новый специалист в офисе · " + expert.role)
    count = opts["count"]
    if not 1 <= count <= 8:
        return await c.ask(
            "Сколько сцен подготовить? Напишите число от 1 до 8 со словом «сцен»."
        )
    try:
        fixed = _direct(task, prior, count)
        if r.get("pending_lines") and not fixed and len(prior) == count and all(prior):
            fixed = prior
    except ValueError as exc:
        return await c.ask(str(exc))
    # No extra model consultations on simple changes to existing copy.
    roles = _crew(
        "" if fixed else r["film_expert"], [] if fixed else addressed, opts["voice"]
    )
    r["agents"] = [
        dict(**c.office.person(x), text="", status="Ожидание", active=False)
        for x in roles
    ]
    r["total"] = len(roles)
    layout = "16:9" if opts["horizontal"] else "9:16"
    look = PALETTES[opts["style"]]
    sound = "с голосом Milena" if opts["voice"] else "без звука"
    r["plan"] = [
        f"Титры · {count} сцен · {layout} · {look} · {sound}",
        "Сохранить MP4 и проверить воспроизведение.",
    ]
    if r["mode"] == "Assistant" or risky(task):
        await c.confirm()

    async def brief():
        return "\n".join(r["plan"])

    await c.call(0, "Согласует формат ролика", None, None, tool=brief)
    design = roles.index("Дизайнер")
    writer = roles.index("Сценарист")

    async def storyboard():
        return f"Композиция {layout} · {look} · 24 кадра/с"

    async def prepare(i):
        if i == design:
            return await c.call(
                i,
                "Выбирает композицию и палитру",
                None,
                None,
                tool=storyboard,
                sources=(0,),
            )
        role = roles[i]
        return await c.call(
            i,
            "Предлагает детали по теме",
            f"Ты {role}. Подготовь две конкретные идеи для коротких титров по теме с точки зрения своей профессии. По-русски, без общих фраз, выдуманных цифр и пояснений. До 50 слов.",
            ctx + "\nПожелание: " + c.office.coach(role),
            limit=145,
            sources=(0,),
        )

    contributors = list(range(1, writer))
    inputs = await c.team(prepare, contributors, parallel)
    if fixed:
        lines = fixed

        async def edit():
            return "\n".join(lines)

        await c.call(
            writer,
            "Сверяет титры с правкой",
            None,
            None,
            tool=edit,
            sources=contributors,
        )
    else:
        keys = (
            ("first", "second", "last")
            if count == 3
            else [f"scene{i + 1}" for i in range(count)]
        )
        result = await c.call(
            writer,
            "Пишет титры",
            f"Напиши связный мини-сюжет из {count} титров по-русски. Каждая строка 3–8 слов, до 75 символов, без номеров, кавычек, тегов, эмодзи и пояснений. Расскажи об указанной теме ясно и конкретно. Используй естественный язык, без штампов. Титры читают вслух. Сохрани явно указанные реплики и предыдущую версию вне запрошенных изменений.",
            ctx
            + "\nВклад команды:\n"
            + "\n".join(inputs)
            + "\nПожелание: "
            + c.office.coach("Сценарист"),
            schema(**dict.fromkeys(keys)),
            max(235, count * 85),
            sources=contributors,
        )
        lines = [" ".join(result[v].split()) for v in keys]
        for m in FRAME.finditer(
            re.sub(r"(?im)^уточнение:\s*", "", re.split(r"(?im)^правка:\s*", task)[-1])
        ):
            lines[int(m[1]) - 1] = m[2].strip()
    for i, line in enumerate(lines):
        if not 3 <= len(line) <= 95:
            r["pending_lines"] = lines
            return await c.ask(
                f"Что написать в сцене {i + 1}? Пришлите «Сцена {i + 1} — текст» длиной от 3 до 95 знаков.",
                agent=writer,
            )
    file = c.output / (r["id"] + ".mp4")
    with tempfile.TemporaryDirectory(prefix="lumo-voice-") as tmp:
        folder = Path(tmp)
        speech = None
        scenes = []
        try:
            if opts["voice"]:
                speaker = roles.index("Диктор")
                speech = folder / "speech.wav"

                async def narrate():
                    scenes[:] = await _narrate(folder, lines, opts)
                    return f"Milena · {sum(v['duration'] for v in scenes):.2f} с"

                await c.call(
                    speaker,
                    "Озвучивает реплики",
                    None,
                    None,
                    tool=narrate,
                    sources=(writer,),
                )
            else:
                scenes = _timed(lines, opts)
        except ValueError as exc:
            r["pending_lines"] = lines
            return await c.ask(
                str(exc), agent=roles.index("Диктор") if opts["voice"] else writer
            )
        r["storyboard"] = dict(opts, scenes=scenes)
        cutter = roles.index("Видеомонтажёр")
        summary = await c.call(
            cutter,
            "Собирает MP4",
            None,
            None,
            tool=lambda: render(
                file,
                scenes,
                opts["style"],
                lambda s: r["agents"][cutter].update(text=s),
                horizontal=opts["horizontal"],
                speech=speech,
            ),
            sources=tuple(range(design, cutter)),
        )
        video_hash = fingerprint(file)
        await c.call(
            cutter + 1,
            "Проверяет воспроизведение",
            None,
            None,
            tool=lambda: verify(file, opts["voice"]),
            sources=(cutter,),
        )
    r.update(
        decoded=dict(video=True,audio=bool(opts["voice"]),sha256=video_hash),
        artifact=file.name, result=f"{summary} · {look} · {sound}\n" + "\n".join(lines)
    )
    c.finish("Готово")
