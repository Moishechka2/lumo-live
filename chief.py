"""Local production desk. Model opinions are inputs, never proof that a file opens."""
import hashlib
import re
import time
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from lxml import html

from site_costs import price_issues

DELIVERIES = {"Готово", "Макет готов", "Прототип игры", "Тренажёр готов", "Черновик"}
RULES = {
    "Координатор": "Назови цель, ответственных и проверяемый результат. Все условия владельца сохраняются.",
    "Проверяющий": "Сопоставь итог с поручением и последней правкой. Верни конкретное расхождение исполнителю.",
    "Сборщик": "Сохрани отдельную открываемую версию. Не меняй файлы прошлой версии.",
    "Браузер": "Открой результат и проверь ключевое действие и мобильный экран.",
    "Редактор": "Проверь язык, названия, суммы, дни недели и явно заданные фразы.",
    "Автор": "Раскрой все заданные темы. Перенеси без потерь названия, расписание и цены.",
    "Копирайтер": "Сохрани заданное имя. Во вступлении объясни пользу простыми словами без выдуманных обещаний.",
    "Программист": "Реализуй требуемые действия. Сохрани исходники и укажи, что осталось проверить.",
    "Сценарист": "Передай последовательность сцен, действия и текст диктора без пропусков.",
    "Диктор": "Передай разборчивую озвучку каждой сцены и длительности реплик.",
    "Оператор": "Сними переходы и действия в исходном проекте. Сверь первый и последний кадры.",
    "Видеомонтажёр": "Собери MP4 в заданном формате, проверь длительность и запрошенный звук.",
    "Дизайнер": "Примени выбранную палитру. Сохрани читабельность на узком экране.",
}


DECISIONS = {
    "goal": ("Цель", "Что должно получиться и для кого?"),
    "method": ("Способ", "Каким способом выполнить задачу? Можно поручить выбор команде."),
    "acceptance": ("Критерий приёмки", "По какому признаку вы примете результат?"),
}
LABELS = {
    "цель": "goal", "способ": "method", "способ решения": "method",
    "метод": "method", "критерий приемки": "acceptance",
    "критерии приемки": "acceptance",
}


# Full, unqualified Russian questions only. An extra condition, a different
# document or a second question must not silently inherit somebody's answer.
_QUESTIONS = (
    ("style.emoji", r"нужны (?:ли )?эмодзи|(?:(?:нужно ли|стоит ли) )?(?:добавить|добавлять|использовать) (?:ли )?эмодзи(?: в текст)?"),
    ("style.cite", r"нужны (?:ли )?(?:ссылки на )?источники|(?:добавить|указать) (?:ли )?(?:ссылки на )?источники"),
    ("style.no_intro", r"нужно (?:ли )?вступление|добавить (?:ли )?вступление"),
    ("style.short", r"(?:написать|ответить) (?:ли )?подробно|нужен (?:ли )?подробный ответ"),
    ("style.plain", r"(?:написать|объяснить) (?:ли )?простым языком"),
    ("meeting.place", r"где (?:(?:будет|проходит|пройдет|состоится|будет проходить) )?встреча|какое место встречи|укажите место встречи"),
    ("meeting.date", r"какая дата встречи|на какую дату назначена встреча|какого числа (?:пройдет |состоится |будет )?встреча|укажите дату встречи"),
    ("meeting.time", r"во сколько (?:начнется |будет |начинается )?встреча|во сколько начало встречи|укажите время начала встречи"),
    ("letter.recipient", r"кому (?:адресовано|предназначено) письмо|для кого (?:это )?письмо|кто (?:адресат|получатель) письма"),
    ("invitation.recipient", r"кому (?:адресовано|предназначено) приглашение|для кого (?:это )?приглашение|кто (?:адресат|получатель) приглашения"),
    ("text.audience", r"кто (?:читатель|аудитория|целевая аудитория) текста|для кого (?:предназначен |написан |этот )?текст|на кого рассчитан текст"),
    ("task.goal", r"какова цель задачи|какая цель у задачи|какую цель преследует задача|уточните цель задачи"),
    ("task.method", r"каким способом (?:нужно )?(?:выполнить|решить) задачу|какой способ решения задачи выбрать"),
    ("task.acceptance", r"какие критерии приемки результата|по каким критериям (?:вы )?(?:оценивать|примете|будете принимать) результат"),
)


def question_key(text):
    plain = " ".join(text.casefold().replace("ё","е").split()).strip(" ?!.…")
    if not re.search(r"\w", plain):
        return ""
    short = re.sub(r"^(?:подскажите|скажите),? (?:пожалуйста,? )?", "", plain)
    for key, pattern in _QUESTIONS:
        if re.fullmatch(pattern, short):
            return key
    # Keep word boundaries, numbers and punctuation inside arbitrary questions.
    return "literal:" + plain


def prior_answer(question, rows):
    """Newest answer on the active branch, including targeted follow-ups."""
    key = question_key(question)
    if not key:
        return None
    for row in rows:
        origins = row.get("answer_origins", {})
        answers = row.get("answers", [])
        for i in reversed(range(len(answers))):
            shown, answer = answers[i]
            original = origins.get(str(i), shown)
            if question_key(original) == key:
                return original, answer.strip()
        if row.get("replaced_brief"):
            break
    return None


# A single event, explicit answers. Do not equate an arbitrary number
# in a draft with a room, or a deadline with the start of a meeting.
_MEETING_FIELDS = {
    "meeting.place": ("Место встречи", re.compile(
        r"\b(?:зал(?:е|а)?|кабинет(?:е|а)?|аудитори[яи])\s*№?\s*\d{1,5}[а-яa-z]?\b", re.I)),
    "meeting.time": ("Начало встречи", re.compile(r"\b(?<!\d:)(?:[01]?\d|2[0-3]):[0-5]\d\b(?!:\d)")),
    "meeting.date": ("Дата встречи", re.compile(
        r"\b(?:0?[1-9]|[12]\d|3[01])\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b",re.I)),
}


def _meeting_value(key, text):
    value=re.sub(r"[\s№]+","",text.casefold())
    if key=="meeting.place":
        return re.sub(r"^(зал|кабинет)[еа]?|^аудитори[яи]",lambda m:m[1] or "аудитория",value)
    return value.lstrip("0")


def _meeting_reply(key, reply):
    """Only accept a complete list of distinct facts including the requested one."""
    reply=re.sub(r"(^|[,;])\s*начало\s+в\s+(?=\d{1,2}:)",r"\1",reply.strip(),flags=re.I)
    parts=re.split(r"[,;]|(?<=\w)\s+в\s+(?=\d{1,2}:)",reply.strip(" \n.!"),flags=re.I)
    values={}
    for part in parts:
        part=part.strip()
        value=re.sub(r"^(?:в|на)\s+","",part,flags=re.I)
        for field,(_,pattern) in _MEETING_FIELDS.items():
            if pattern.fullmatch(value):
                if field in values:return {}
                if field=="meeting.date":
                    day,month=value.casefold().split()
                    if int(day)>{"февраля":29,"апреля":30,"июня":30,"сентября":30,"ноября":30}.get(month,31):
                        return {}
                values[field]=value
                break
        else:return {}
    return values if key in values else {}


def meeting_updates(run, *, latest_only=False):
    """Derive constraints from the active run. Never persist a second copy of owner answers."""
    answers=run.get("answers",[])
    if not answers:return {}
    original=run["task"]
    for _,reply in reversed(answers):
        original=original.removesuffix("\nУточнение: "+reply.strip())
    if not re.search(r"(?i)\b(?:приглашени|объявлени|анонс)\w*",original):return {}
    if re.search(r"(?i)\b(?:несколько|(?:две|три|четыре|\d+)\s+встреч[иу]?|расписани\w*|переведи|сравни|встречи в разных|встречи по|"
                 r"регистраци\w*|дедлайн\w*|окончани\w*|встреч[ауи] и встреч[ауи]|"
                 r"срок\w*|начал[ао] сбора|сбор гостей|не указывай|без (?:адреса|времени|даты))\b",original):return {}
    updates={}
    for i,(question,reply) in enumerate(answers):
        if latest_only and i!=len(answers)-1:continue
        key=question_key(run.get("answer_origins",{}).get(str(i),question))
        # A later answer to another question can qualify an earlier decision.
        for field in list(updates):
            if _MEETING_FIELDS[field][1].search(reply):updates.pop(field)
        if key not in _MEETING_FIELDS:continue
        updates.pop(key,None)
        values=_meeting_reply(key,reply)
        if any(len({_meeting_value(field,m[0]) for m in _MEETING_FIELDS[field][1].finditer(original)})>1
               for field in values):continue
        updates.update(values)
    return updates


def meeting_context(updates):
    if not updates:return ""
    return "\nУточнения владельца для этой встречи заменяют прежние значения.\n"+"\n".join(
        f"{_MEETING_FIELDS[k][0]} — {v}" for k,v in updates.items())


def meeting_issue(text, updates, *, final=False):
    for key,value in updates.items():
        label,pattern=_MEETING_FIELDS[key]
        found={_meeting_value(key,m[0]) for m in pattern.finditer(text)}
        if (found or final) and found!={_meeting_value(key,value)}:
            return f"{label} по последнему ответу владельца — {value}. Исправь эту часть."
    return ""


def review_order(task,updates):
    """Keep earlier values in history, not in the acceptance checklist."""
    for key,value in updates.items():
        task=_MEETING_FIELDS[key][1].sub(value,task)
    return task


def question_from(answer):
    if isinstance(answer,dict):
        answer=answer.get("task1",answer.get("reason",""))
    match=re.match(r"(?is)^\s*(?:\*\*)?вопрос\s*[:：]\s*(?:\*\*)?(.+)",answer)
    return match[1].strip() if match else ""


def declared(text):
    """Only explicit owner fields, never infer a conflict from model output."""
    for line in text.splitlines():
        name,sep,value=line.partition(":")
        key=LABELS.get(name.strip().casefold().replace("ё","е"))
        if sep and key:
            yield key,value.strip()


def decision_gap(run,parent):
    """Missing optional fields stay optional. Carry resolved choices into edits."""
    choices={k:[v] for k,v in parent.get("agreed",{}).items() if k in DECISIONS}
    if not run.get("retry_of"):
        order=run.get("revision") if run.get("parent") else run["task"].split("\nУточнение: ",1)[0]
        changed=set()
        for field,value in declared(order or ""):
            if field not in changed:
                choices[field]=[]
                changed.add(field)
            choices[field].append(value)
    resolutions=run.get("resolutions",{})
    inherited=len(parent.get("answers",[])) if run.get("retry_of") else 0
    for index,(_,reply) in enumerate(run.get("answers",[])):
        if index<inherited:
            continue
        field=resolutions.get(str(index))
        pairs=list(declared(reply))
        if field in DECISIONS and not pairs:
            pairs=[(field,reply.strip())]
        for k,value in pairs:
            if k==field:
                choices[k]=[]
                field=None
            choices.setdefault(k,[]).append(value)
    agreed={}
    unresolved=[]
    for field,(title,prompt) in DECISIONS.items():
        if field not in choices:
            continue
        options={}
        for value in choices[field]:
            if value.casefold().strip(" .?!…") not in {"","не знаю","не определено","не определена","уточнить","пока не знаю"}:
                options.setdefault(" ".join(value.casefold().split()).rstrip("."),value)
        if len(options)==1:
            agreed[field]=next(iter(options.values()))
        elif options:
            variants=" или ".join("«"+v[:125]+"»" for v in list(options.values())[:3])
            unresolved.append((field,f"{title}. Указаны разные варианты — {variants}. Какой вариант использовать?"))
        else:
            unresolved.append((field,prompt))
    run["agreed"]=agreed
    return unresolved[0] if unresolved else None


def brief(run, role, title):
    rule = RULES.get(role, "Передай конкретный результат своей части и укажи недостающие данные.")
    if role=="Координатор" and run.get("edit_request"):
        rule = "Измени только запрошенные поля. Проверь сохранность предыдущей версии."
    return {"job":title,"criterion":rule}


def start(run, lead):
    return run.setdefault("supervision", dict(name=lead, state="В работе", returns=[]))


def send_back(run, role, reason):
    team = run.get("supervision")
    if team:
        item = {"role":role, "reason":reason[:460]}
        if team["returns"][-1:] != [item]:
            team["returns"].append(item)
        team["state"]="Доработка"


def fingerprint(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size==0:
        raise ValueError(f"Файл {path.suffix} отсутствует или пуст.")
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def checked(path, expected=None):
    value=fingerprint(path)
    if expected and value!=expected:
        raise ValueError(f"Файл {path.suffix} изменился после проверки.")
    return dict(name=path.name,bytes=path.stat().st_size,sha256=value)


def release(folder, run):
    key = run["id"]
    name = run.get("artifact")
    if not re.fullmatch("[0-9a-f]{32}", key) or name not in (key+".mp4",key+".html"):
        raise ValueError("Нет файла именно для этой версии проекта.")
    path = Path(folder)/name
    if path.parent.is_symlink():
        raise ValueError("Не удалось подтвердить папку проекта.")
    kind = run.get("kind")
    files = [checked(path,run.get("source_hash"))]
    steps = []
    if path.suffix==".mp4":
        proof = run.get("decoded") or {}
        voice = kind=="movie" or bool(run.get("film_input")) or run.get("storyboard",{}).get("voice")
        if proof.get("sha256")!=files[0]["sha256"] or not proof.get("video") or (voice and not proof.get("audio")):
            raise ValueError("Нет проверки воспроизведения запрошенных дорожек этой версии.")
        steps.append("MP4 декодирован" + (", проверена звуковая дорожка" if voice else ""))
    else:
        raw = path.read_text(encoding="utf-8")
        if not re.search(r"(?i)<(?:html|title|main|body)\b",raw):
            raise ValueError("Файл не содержит страницы.")
        try:
            page = html.document_fromstring(raw)
        except (ValueError,TypeError):
            raise ValueError("Страница не открывается.") from None
        # HTML permits omitting the body tag. libxml may attach <main> to <head>.
        if not page.xpath("//main[normalize-space(.) or *]|//body/*[not(self::style)]|//body/text()[normalize-space()]|//script[normalize-space(.)]"):
            raise ValueError("Пустая страница.")
        steps.append("Страница открывается")
        if kind=="text" and run.get("signal_refs"):
            from radar import source_text
            expected=source_text(run,run["signal_refs"])
            if run.get("signal_refs_hidden"):
                if page.xpath("//main/aside") or re.search(r"\[[1-3]\]|https?://",page.text_content()):
                    raise ValueError("В документе остались ссылки после отказа владельца.")
                steps.append("Номера источников сверены с карточками. По просьбе владельца ссылки скрыты")
            elif not any(node.text_content().startswith(expected) for node in page.xpath("//main/aside")):
                raise ValueError("В документе отсутствует справка к выбранным источникам.")
            else:
                steps.append("Номера источников сверены с карточками, даты и ссылки сохранены в документе")
        if kind=="site" and run.get("project"):
            from projects import render
            project=run["project"]
            if render("site",project)!=raw:
                raise ValueError("Разметка отличается от принятой версии.")
            if not (run.get("source_text") or run.get("base_project")):
                if not run.get("site_reviews") or run["site_reviews"][-1]["coverage"]!="PASS":
                    raise ValueError("Страница не прошла сверку с поручением.")
                if issues:=price_issues(run["task"],[v for k,v in project.items() if k=="lead" or k.startswith("body")]):
                    raise ValueError(issues[0])
            if run.get("price_change"):
                from site_costs import price_edit
                from projects import apply_fields
                original = apply_fields("site", run["base_project"], run.get("initial_changes",{}))
                expected = price_edit(original,run["edit_request"])
                if not expected or project!={**original,**expected}:
                    raise ValueError("Вместе с ценой изменились другие поля.")
                steps.append("Изменена только заданная цена")
            steps.append("Разделы совпадают с проверенной страницей")
        if kind=="interactive" and run.get("workspace"):
            frames=run.get("frames",[])
            if len(frames)!=3 or not frames[1].get("click") or not frames[2].get("mobile"):
                raise ValueError("Нет подтверждения действия или мобильного экрана.")
            steps.append("Проверены действие и мобильный экран")
    extra = []
    if run.get("film_input"):
        pack=run.get("edit_pack") or {}
        if pack.get("name")!=key+".editing.zip" or not pack.get("sha256"):
            raise ValueError("Нет дорожек этой версии для повторного монтажа.")
        extra.append((".editing.zip",pack["sha256"]))
    if run.get("book") or kind=="ledger":
        if run.get("book")!=key+".xlsx" or not run.get("book_hash"):
            raise ValueError("Отсутствует книга этой версии.")
        extra.append((".xlsx",run["book_hash"]))
    if ws:=run.get("workspace"):
        if not ws.get("archive_hash"):
            raise ValueError("Нет подтверждённого архива.")
        extra.append((".zip",ws["archive_hash"]))
    for suffix,digest in extra:
        file = path.with_suffix(suffix)
        files.append(checked(file,digest))
        try:
            with ZipFile(file) as z:
                if not z.namelist() or z.testzip() is not None:
                    raise ValueError("Повреждён архив проекта.")
                if suffix==".editing.zip" and not set(("video.mp4","voice.wav","captions.srt","storyboard.html","script.txt","scenes.json")).issubset(z.namelist()):
                    raise ValueError("Не все исходные материалы попали в архив.")
        except BadZipFile:
            raise ValueError("Не удалось открыть архив проекта.") from None
        steps.append("Дорожки для монтажа проверены" if suffix==".editing.zip" else suffix[1:].upper()+" открывается")
    return files, steps


def close(folder,run,state):
    """Only verified candidate files may become a new deliverable. Never promote a draft."""
    team=run.get("supervision")
    if team is None:
        return state
    team["state"]=state
    if state not in DELIVERIES:
        if state=="Нужна доработка" and not team["returns"]:
            send_back(run,"Команда",run.get("result") or "Не выполнены условия поручения.")
        return state
    if state=="Черновик" and not run.get("artifact"):
        return state
    try:
        files,checks = release(folder,run)
    except (ValueError, OSError, UnicodeError, KeyError) as err:
        reason = "Не удалось открыть файлы этой версии." if isinstance(err,OSError) else str(err)[:240]
        send_back(run, "Видеомонтажёр" if run.get("artifact","").endswith(".mp4") else "Сборщик",reason)
        team["accepted"]=False
        run.pop("artifact",None)
        run["result"]="Руководитель вернул работу. "+reason
        return "Нужна доработка"
    run["source_hash"]=files[0]["sha256"]
    if run.get("kind")=="text" and run.get("emoji_checked"):
        checks.append("В итоговом тексте есть эмодзи по просьбе владельца"
                      if run["emoji_checked"]=="required" else
                      "В итоговом тексте не обнаружены распространённые эмодзи")
    if run.get("browser_receipt",{}).get("reused_from"):
        checks.append("Использован прежний протокол Chrome для того же файла и условий")
    if state=="Готово" and run["artifact"].endswith(".mp4"):
        audio=bool(run["decoded"].get("audio"))
        run["review_pending"]=True
        team.update(accepted=False, checked_at=time.time(), files=files, checks=checks,
                    state="Нужны просмотр и прослушивание" if audio else "Нужен просмотр")
        return "На проверке"
    accepted = state!="Черновик"
    team.update(accepted=accepted, checked_at=time.time(), files=files, checks=checks,
                state="Принято" if accepted else "Требуется проверка содержания")
    return state


def review_export(folder,run,command):
    """Only explicit feedback on this particular export can finish the job."""
    digest=run.get("source_hash")
    if (run.get("state")!="На проверке" or not run.get("review_pending") or
            not digest or digest!=command.get("digest") or
            run.get("artifact")!=run["id"]+".mp4"):
        raise ValueError("Этот экспорт уже проверен или изменился.")
    team=run["supervision"]
    decision=command.get("decision")
    audio=bool(run["decoded"].get("audio"))
    if decision=="accept":
        if command.get("confirmed")!=("watched_listened" if audio else "watched"):
            raise ValueError("Сначала проверьте готовый экспорт.")
        from scene_request import evidence
        labels=evidence(run)
        if labels and command.get("observed")!="|".join(str(i) for i in range(len(labels))):
            raise ValueError("Подтвердите показанные действия по каждому пункту или верните на доработку.")
        files,_=release(folder,run)
        if files!=team["files"]:
            raise ValueError("Состав файлов изменился.")
        note="Владелец подтвердил просмотр"+(" и прослушивание" if audio else "")
        if labels:
            team["observed"]=dict(sha256=digest,criteria=labels)
        team["checks"].append(note)
        team.update(accepted=True,state="Принято")
        run["state"]="Готово"
    elif decision=="return":
        note=command.get("note","").strip()
        if not 1<=len(note)<=460:
            raise ValueError("Укажите, что исправить, до 460 символов.")
        if run.get("kind")=="video":
            from movie import scene_checks,options_for,_duration_text
            # Keep the form editable if an explicit new length would strand a cue.
            seconds=options_for(_duration_text(note))["seconds"]
            checks=scene_checks(dict(run,owner_return=note),seconds)
            if checks.get("error"):
                raise ValueError(checks["error"])
        send_back(run,"Видеомонтажёр",note)
        run["owner_return"]=note
        team["accepted"]=False
        run["state"]="Нужна доработка"
    else:
        raise ValueError("Укажите решение по ролику.")
    team.update(checked_at=time.time(),reviewed_hash=digest)
    run.pop("review_pending")
    run["events"].append([team["checked_at"],0,run["state"]+" · "+note])
