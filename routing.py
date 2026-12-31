"""Read-only staffing plan. Never invoke a model or tools from the unfinished composer."""

import re
import addressing
import radar
import scene_request
from readiness import VAGUE, inspect_draft

from office import EDIT_BRIEF, local_option
from screen_movie import TOUR, sample
from reel import VERTICAL
from studio import kind, risky, unsupported_features
from web_workspace import identified
from workbench import PREFIX
from mac_project import LOCAL
from workbench import ROLES as WORKSHOP

CREATE_APP = re.compile(
    r"(?i)^\s*(?:создай|собери|разработай|сделай|напиши)\s+(?:мне\s+)?(?:локальное\s+)?(?:веб-?)?приложение\b"
)

ROUTES = {
    "movie": (
        "Обзор в MP4 с озвучкой",
        [
            "Координатор",
            "Сценарист",
            "Диктор",
            "Оператор",
            "Браузер",
            "Видеомонтажёр",
            "Проверяющий",
        ],
    ),
    "interactive": ("Интерактивный проект", WORKSHOP),
    "school": (
        "Учебный проект",
        [
            "Координатор",
            "Исследователь",
            "Методист",
            "Дизайнер",
            "Редактор",
            "Программист",
            "Браузер",
            "Проверяющий",
        ],
    ),
    "source_site": (
        "Сайт из материалов",
        ["Координатор", "Сборщик", "Браузер", "Проверяющий"],
    ),
    "lessons": ("Материалы уроков", ["Сборщик", "Браузер", "Проверяющий"]),
    "video": (
        "MP4 с титрами без звука",
        ["Координатор", "Сценарист", "Видеомонтажёр", "Проверяющий"],
    ),
    "ledger": (
        "Таблица и CSV",
        ["Координатор", "Аналитик", "Сборщик", "Браузер", "Проверяющий"],
    ),
    "pairs": (
        "Игра на память",
        ["Координатор", "Гейм-дизайнер", "Сборщик", "Браузер", "Проверяющий"],
    ),
    "paper": ("Учебный тренажёр без сделок", ["Биржевой тренажёр", "Браузер"]),
    "birds": ("Игра с кормушкой", ["Гейм-дизайнер", "Браузер"]),
    "game_request": ("Уточнение механики игры", ["Координатор"]),
    "site": (
        "Локальный сайт",
        [
            "Координатор",
            "Дизайнер",
            "Автор",
            "Копирайтер",
            "Сборщик",
            "Браузер",
            "Проверяющий",
        ],
    ),
    "reef": (
        "Аквариум в браузере",
        [
            "Координатор",
            "Иллюстратор",
            "UX-дизайнер",
            "Копирайтер",
            "Сборщик",
            "Браузер",
            "Проверяющий",
        ],
    ),
}


def initial_route(task, route, auto_project):
    if TOUR.match(task):
        return "movie"
    extra = (
        auto_project
        and route == "site"
        and not identified(task)
        and bool(unsupported_features(task))
    )
    if (
        route == "interactive"
        or PREFIX.match(task)
        or LOCAL.match(task)
        or sample(task)
        or extra
        or CREATE_APP.search(task)
    ):
        return "interactive"
    if route == "site" and identified(task):
        return "school"
    return route


def requested_media(task):
    """Strip only explicit exclusions for classification, never edit the brief."""
    excluded = (r"(?:(?:чужих|чужой|заимствованной|готовых|звуковых|фоновой)\s+)?"
                r"(?:кадров|музыки|шумов|эффектов|футажей|файлов|голоса|звука|озвучки)")
    return re.sub(r"\bбез\s+" + excluded + r"(?:\s*(?:,|\bи\b)\s*" + excluded + r")*\b",
                  "", task, flags=re.I)


def video_gaps(task, route):
    """Capabilities absent from the title renderer, shared by preview and execution."""
    if route != "video":
        return []
    text = requested_media(task).casefold().replace("ё", "е")
    # A reference, a topic, or a forbidden editor is not an output requirement.
    text = re.sub(r"https?://\S+|(?:референс|пример)\s*:[^.!?\n]+", "", text)
    text = re.sub(r"\b(?:без|не (?:используй(?:те)?|в)|вместо|про|о|для)\s+(?:cap\s*cut|капкат)\b", "", text)
    text = re.sub(r"\b(?:без|не (?:нужн[аы]|добавляй(?:те)?))\s+(?:анимаци[ию] персонажей|звуков\w* эффект\w*|шум\w*)\b", "", text)
    gaps = []
    if re.search(r"\b(?:cap\s*cut|капкат(?:е|ом)?)\b", text):
        gaps.append("Монтаж и экспорт в CapCut")
    if re.search(r"\b(?:аниме[- ](?:видео|ролик)|анимаци\w* (?:движения |двух )?(?:геро|персонаж)|"
                 r"анимируй(?:те)? (?:геро|персонаж)|(?:создайте|создай|нарисуй(?:те)?) (?:исходный )?видеоряд)", text):
        gaps.append("Создание исходной анимации")
    if re.search(r"\b(?:добавь(?:те)?|нужны|с|со)\s+(?:синхронн\w* )?(?:звуков\w* эффект\w*|шумами|шумы|звуками)\b", text):
        gaps.append("Монтаж звуковых эффектов")
    return gaps


def alternative(task, route):
    if route == "video":
        task = requested_media(task)
    offer = local_option(task)
    if route=="text" and offer and offer[1]=="План поиска" and radar.digest_request(task):
        return None
    if route != "video":
        return offer
    if offer and offer[1] not in ("Сценарий", "Описание звука"):
        return offer
    text = re.sub(
        r"\b(?:без|убери|отключи)\s+(?:звука|звук|музыки|музыку|озвучки|голоса|аудио|диктора)\b",
        "",
        task.casefold().replace("ё", "е"),
    )
    if re.search(
        r"\b(?:музык|саундтрек|песн|трек|клип|нарез|моих|моего|файлов|аудио|mp3|wav|эффект\w* звука|съемк|футаж|из кадров|из фото|звук\w* эффект)",
        text,
    ):
        return (
            "Для такого монтажа нужны исходные материалы или инструменты, которых пока нет в Live.",
            "Сценарий",
            "Составь текстовый сценарий и план монтажа без создания медиафайлов.",
        )
    return None


def preview(core, task, mode, selected, *, quota=None):
    if (
        len(task) > 4096
        or not task.strip()
        or mode not in ("Assistant", "Swarm", "Autopilot")
    ):
        raise ValueError("Проверьте режим и длину мысли.")
    office = core.office
    if len(selected) > 6 or any(v not in office.entries for v in selected):
        raise ValueError("Выберите сотрудников из офиса.")
    hit = (
        addressing.address(office, task)
        if not selected
        else addressing.Address(task, [])
    )
    if hit.unresolved or not hit.task:
        return {
            "people": [
                {
                    "role": "Координатор",
                    "name": office.entries["Координатор"].name,
                    "new": False,
                    "why": "Уточнение",
                }
            ],
            "format": "Уточнение",
            "hint": "Укажите имя из списка" if hit.unresolved else "Введите поручение",
            "route": "address",
            "checks": inspect_draft(core, task, mode, "address", [], []),
        }
    task = hit.task
    parent=scene_request.previous(core,task) if not selected and not hit.roles else None
    if parent:task=parent["task"]+"\nПравка: "+task
    if not selected and scene_request.LOOKUP.fullmatch(task):
        return dict(route="video_lookup",format="Найти ролик",hint="Открыть последний проект без генерации",
                    people=[],checks=dict(files=[],tools=[],missing=[],question="",confirm=False,codex=False,paused=False,label="История видео",permission="На Mac",notes=[]))
    active = []
    route = (
        "text" if selected else initial_route(task, kind(task), core.interactive_offers)
    )
    from wan_office import PREFIX as WAN,ROLES as WAN_ROLES,prepare,installed
    moving=route=="video" and scene_request.action(task) and not video_gaps(task,route)
    if route=="video" and (WAN.match(task) or moving):
        missing=[]
        try:
            request=dict(task=task)
            if parent:
                request["revision"]=hit.task
                scene_request.inherit_feedback(parent,request)
            job=prepare(request,action=not WAN.match(task))
            hint=("Правка · "+parent["task"][:78]+" · " if parent else "")+("План с озвучкой" if job.get("voice") else "Немой план")+f" · {job['seconds']} с · 16 кадров/с"
            if scene_request.follow(task):hint="Уточните действие в кадре"
        except ValueError as exc:
            hint=str(exc)
            missing.append(hint)
        if not installed():missing.append("Локальная установка Wan 2.1")
        return dict(route=route,format="Wan 2.1 · видеопроба MP4",hint=hint,
                    people=[dict(role=k,name=office.entries[k].name,new=False,why="Видеопроба") for k in WAN_ROLES],
                    checks=dict(files=["MP4"],tools=["Wan 2.1 · MLX"],missing=missing,question="",
                                confirm=mode=="Assistant" or risky(task),codex=False,paused=False,
                                label=missing[0] if missing else hint,permission="На Mac",
                                notes=["Понадобится свободная память. Просмотр обязателен."]))
    gaps = video_gaps(task, route)
    if gaps:
        lead = office.entries["Координатор"]
        return dict(route=route, format="MP4 · нужны инструменты", hint=" · ".join(gaps),
                    people=[dict(role="Координатор", name=lead.name, new=False, why="Проверка возможностей")],
                    checks=dict(files=[], tools=[], missing=gaps, question="", confirm=False, codex=False,
                                paused=False, label="Нет доступа · "+", ".join(gaps), permission="На Mac",
                                notes=["Офис умеет собирать титры. Они не заменят запрошенный видеоряд."]))
    option = (
        None
        if selected
        or route in ("movie", "interactive", "school", "lessons", "source_site")
        else alternative(task, route)
    )
    hint = "Подтверждение плана" if mode == "Assistant" or risky(task) else "На Mac"
    if option:
        hint = "Нужно уточнение · " + option[1]
        roles = ["Координатор"]
        label = "Правка изображения" if option[1] == EDIT_BRIEF else "Сначала вопрос"
    elif route == "ledger":
        from ledger import roles_for

        roles = roles_for(task, hit.roles)
        label = "Таблица · XLSX и CSV"
    elif route == "video":
        from movie import roles_for, options_for

        settings = options_for(task, hit.roles)
        roles = roles_for(office, task, hit.roles, settings=settings)
        label = "MP4 с озвучкой" if settings["voice"] else "MP4 с титрами"
    elif route in ROUTES:
        label, roles = ROUTES[route]
        if route == "movie" and VERTICAL.search(task):
            label = "Рилс 9 × 16 · голос и субтитры"
        if route == "interactive" and LOCAL.match(task):
            hint = "Код и проверка на этом Mac"
            label = "Приложение на Mac"
        elif route == "interactive" and not sample(task):
            hint = (
                "Отправка задачи в Codex"
                if PREFIX.match(task)
                else "Требуется согласие на Codex"
            )
    elif hit.workers:
        label = "Документ"
        roles = ["Координатор", *hit.workers, "Проверяющий"]
    else:
        label = "Текстовая консультация" if selected else "Документ"
        active, _ = office.crew(
            task, {}, "preview", mode == "Swarm", selected, preview=True
        )
        roles = ["Координатор"] + [a["role"] for a in active] + ["Проверяющий"]
    reasons = (
        {v["role"]: v["why"] for v in active}
        if not option and route not in ROUTES
        else {}
    )
    assignments = office.assignments(task, roles) if route=="text" and not option else {}
    people = []
    for role in roles:
        entry = office.entries.get(role)
        people.append(
            {
                "role": role,
                "focus": assignments.get(role,""),
                "name": entry.name if entry else "",
                "new": not entry,
                "why": "Выбран владельцем"
                if role in hit.roles
                else reasons.get(role, ""),
            }
        )
    checks = inspect_draft(core,task,mode,route,hit.roles,roles,option,quota)
    if route=="text" and not option and radar.digest_request(task):
        checks["notes"].append("По имеющимся лентам отдела актуальности. Для выпуска нужны свежие карточки.")
    if checks["question"] and not option and route not in ("game_request","movie"):
        hint = "Сначала уточнение"
    return {"people": people, "format": label, "hint": hint, "route": route, "checks":checks}
