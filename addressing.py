"""Resolve a deliberate salutation without treating mail addresses and prose as commands."""

import re
from dataclasses import dataclass

from workforce import CORE, SPECIAL, norm, valid_name

_LUMO = re.compile(r"(?i)^\s*(?:люмо|люмио|lumo|lumio)\b[\s,:—-]+")
_SPLIT = re.compile(r"^\s*(?:[,;+&]|\s+и\s+)\s*", re.I)
_END = re.compile(r"^[,:;—–\-\s]+")
_COMMANDS = {
    "подготовьте": "подготовь",
    "напишите": "напиши",
    "создайте": "создай",
    "сделайте": "сделай",
    "соберите": "собери",
    "объясните": "объясни",
    "помогите": "помоги",
    "покажите": "покажи",
    "предложите": "предложи",
    "расскажите": "расскажи",
    "рассчитайте": "рассчитай",
    "спланируйте": "спланируй",
    "составьте": "составь",
    "придумайте": "придумай",
    "снимите": "сними",
    "сравните": "сравни",
    "проанализируйте": "проанализируй",
    "проверьте": "проверь",
    "переведите": "переведи",
    "смонтируйте": "смонтируй",
}


@dataclass
class Address:
    task: str
    roles: list[str]
    unresolved: str = ""

    @property
    def workers(self):
        return [r for r in self.roles if r not in CORE]


def _consume(office, subject, *, first=False):
    mention = subject.startswith("@")
    text = subject[1:].lstrip() if mention else subject
    if mention:
        quoted = re.match(r'[«"]([^»"]{1,53})[»"]', text)
        if quoted:
            try:
                name = valid_name(quoted[1])
            except ValueError:
                return "", text[quoted.end() :], quoted[1]
            found = office.find(name)
            return (found.role if found else name), text[quoted.end() :], ""
    candidates = {}
    for e in office.entries.values():
        candidates.setdefault(e.name, e.role)
        if e.alias:
            candidates.setdefault(e.alias, e.role)
        if mention:
            candidates[e.role] = e.role
    if mention:
        for name, *_ in SPECIAL:
            candidates.setdefault(name, name)
    for name in sorted(candidates, key=len, reverse=True):
        if norm(text[: len(name)]) != norm(name):
            continue
        remainder = text[len(name) :]
        if remainder and not re.match(r"[\s,:;—–+&-]", remainder):
            continue
        if not mention:
            if not remainder or not re.match(r"(?i)^\s*(?:[,;:—–+&-]|и\s)", remainder):
                continue
            if first and text[:1].islower() and not remainder.startswith((",", ":")):
                continue
        return candidates[name], remainder, ""
    if mention:
        handle = re.match(r"[^\s,;:—–+&]{1,60}", text)
        if handle:
            return "", text[handle.end() :], handle[0]
    return None


def address(office, raw):
    stripped = raw.strip()
    subject = _LUMO.sub("", stripped, count=1)
    if not subject or not stripped:
        return Address(stripped, [])
    result = _consume(office, subject, first=True)
    if result is None:
        return Address(stripped, [])
    roles = []
    while result:
        role, rest, missing = result
        if missing:
            return Address(_END.sub("", rest).strip(), roles, missing)
        if role not in roles:
            roles.append(role)
        if len(roles) > 6:
            return Address(_END.sub("", rest).strip(), roles[:6], "…")
        next_text = _SPLIT.sub("", rest, count=1)
        if next_text == rest and not rest.lstrip().startswith("@"):
            break
        result = _consume(office, next_text.lstrip())
    task = _END.sub("", rest, count=1).strip()
    first = task.split(maxsplit=1)
    if first and first[0].lower() in _COMMANDS:
        task = " ".join([_COMMANDS[first[0].lower()], *first[1:]])
    return Address(task, roles)


def request_details(office, item):
    hit = address(office, item["task"])
    if hit.roles or hit.unresolved:
        item["raw_task"] = item["task"]
        item["addressed"] = hit.roles
        item["task"] = hit.task
        if hit.unresolved:
            item["unknown_address"] = hit.unresolved
        if not hit.task:
            item["missing_order"] = True
    return hit


def apply_reply(office, item, note):
    if item.get("unknown_address"):
        if norm(note) not in ("авто", "автоматически", "подбери сам"):
            hit = address(office, "@" + note.strip().lstrip("@") + ":")
            if hit.unresolved or hit.task or not hit.roles:
                raise ValueError(
                    "Укажите имя или роль из раздела «Люди», например Кисточка. Можно ответить «Авто»."
                )
            roles = list(dict.fromkeys([*item.get("addressed", []), *hit.roles]))
            if len(roles) > 6:
                raise ValueError(
                    "В этой группе уже шесть участников. Для продолжения ответьте «Авто»."
                )
            item["addressed"] = roles
        item.pop("unknown_address", None)
        return item["task"]
    if item.pop("missing_order", False):
        return note.strip()
    return None


def register(office, item):
    new = []
    for role in item.get("addressed", []):
        if role in office.entries:
            continue
        person, created = office.specialist(
            "Пригласи агента «" + role + "»", "", item["id"]
        )
        if person is None:
            raise ValueError("Не удалось назначить специалиста. Уточните профессию.")
        if created:
            new.append(person.role)
    return new
