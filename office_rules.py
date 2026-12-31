"""Local AutoSkill policy adapter. Only owner corrections can provide evidence.
No message text, secrets, generated answers or user files are added to the skill.
"""
from functools import lru_cache
import hashlib
from pathlib import Path
import re
from chief import question_key
from skills import PROFILES,read_skill

SOURCE=Path(__file__).parent/"skills/autoskill/SKILL.md"
BLOB="e6c00ff30dbda5fd22ec999dd7ed23d5fa65bfd3"
# The first two policies were explicitly prescribed for this office.
POLICIES={
    "unchanged": ("Браузер","Не повторяй успешную проверку без изменения файла, условий или причины."),
    "playback": ("Проверяющий","Для приёмки видео нужны просмотр экспорта и прослушивание его звука."),
}
# Descriptive equivalence classes. Store a safe local instruction, never quote
# a revision into an unrelated project. Unknown feedback stays in its own run.
FAMILIES={
    "short": (r"(?:пиши|напиши|делай|сделай|сформулируй|нужно|хочу)\s+(?:тексты? |ответы? |фразы? )?(?:ещ[её] )?(?:короче|покороче|кратко|кратче|лаконичнее)|(?:меньше|без)\s+воды",
              "Пиши короче. Удали вводные фразы и повторы, сохрани конкретные условия."),
    "plain": (r"без канцелярит[а]?|(?:пиши|напиши|сформулируй) (?:более )?(?:проще|простым языком|человеческим языком)",
              "Используй простой язык и конкретные глаголы, избегай канцелярита."),
    "emoji": (r"без (?:смайл(?:ов|иков)|эмодзи)|(?:убери|убрать|не (?:добавляй|ставь|используй)) (?:все )?(?:эмодзи|смайл(?:ы|ики))",
              "Оставь текст без эмодзи и смайлов."),
    "cite": (r"(?:добавь|укажи|покажи|приводи|указывай) (?:ссылки на )?(?:перво)?источники",
              "Для фактов укажи доступные первоисточники. Не придумывай ссылки."),
    "no_intro": (r"без (?:вступления|предисловия)|(?:убери|удали) (?:предисловие|вступление)",
              "Начни сразу с главного, без вступления."),
}
WRITERS={"Редактор","Копирайтер","Автор","Сценарист","Редактор документов","Корректор","Методист"}
EXCEPTIONS={
    "short":r"\b(?:подробно|подробнее|разв[её]рнуто|не сокращай|не укорачивай)\b",
    "plain":r"\b(?:официально-делов\w*|канцелярским языком|в канцелярском стиле)\b",
    "emoji":r"\b(?:с (?:эмодзи|смайликами)|(?:добавь|используй|оставь|сохрани) (?:\d+ |один |два )?(?:эмодзи|смайлик\w*))\b",
    "cite":r"\b(?:без (?:ссылок|источников)|не (?:указывай|добавляй|приводи) (?:ссылки|источники))\b",
    "no_intro":r"\b(?:с (?:коротким |небольшим )?(?:вступлением|предисловием)|(?:добавь|оставь|сохрани) (?:вступление|предисловие))\b",
}
TOPICS={"text":"Тексты","site":"Сайты","video":"Видео","movie":"Видео","school":"Учебные материалы","interactive":"Приложения"}
# Limit hard checks to recognizable pictographs. Ordinary digits, arrows,
# punctuation, and the style of the prose are not proof of a violation.
PICTOGRAPH=re.compile(
    r"[\U0001F300-\U0001F64F\U0001F680-\U0001F6FF\U0001F7E0-\U0001F7EB\U0001F900-\U0001F9FF\U0001FA70-\U0001FAFF]"
    r"|[\u2600-\u27bf]\ufe0f|[\U0001F1E6-\U0001F1FF]{2}|[✨⭐✅❌⚡](?!\ufe0e)"
)


def overridden(family,task):
    pattern=EXCEPTIONS.get(family)
    if not pattern:return False
    for instruction in reversed(re.split(r"(?im)^(?:Правка|Уточнение):\s*",task)):
        if classify(instruction)==family:return False
        if family=="emoji" and (PICTOGRAPH.search(instruction) or
                re.search(r"(?i)\b(?:дословно|без изменений|сохрани оригинал|с emoji|добавь emoji)\b",instruction)):
            return True
        if re.search(r"(?<!не )"+pattern," ".join(instruction.split()),re.I):return True
    return False


# Explicit binary owner answers on this branch only. The boolean denotes the
# reply to the positive question, not whether the learned rule is enabled.
# Each tuple contains (answer compatible with the learned rule, no, yes).
STYLE_ANSWERS={
    "emoji": (False, "Без эмодзи.", "Добавь эмодзи к полным фразам. Не заменяй ими слова."),
    "cite": (True, "Без ссылок на источники.", "Укажи источники. Не выдумывай ссылки."),
    "short": (False, "Ответь кратко.", "Ответь подробно."),
    "plain": (True, "Владелец отказался от упрощения языка.", "Пиши простым языком."),
    "no_intro": (False, "Без вступления.", "Добавь вступление."),
}


def format_reply(question,note):
    """Only parse complete, unqualified decisions. Do not learn these as global rules."""
    asked=question_key(question).removeprefix("style.")
    if question and asked not in STYLE_ANSWERS:
        return {}
    text=" ".join(note.casefold().split()).strip(" .!…")
    text=re.sub(r"^(?:теперь |в этот раз )?(?:(?:напиши|сделай|давай) )?(?=без |со? )","",text)
    text=re.sub(r"\bбез (ссылок|источников|эмодзи) и (ссылок|источников|эмодзи)\b",
                r"без \1 и без \2",text)
    text=re.sub(r"\bсо? (ссылками|источниками|эмодзи) и (ссылками|источниками|эмодзи)\b",
                r"с \1 и с \2",text)
    choices={}
    for i,clause in enumerate(re.split(r"\s*[,;.!]+\s*(?:(?:но|и|а) )?|\s+(?:но|и|а)\s+",text)):
        if not i and asked in STYLE_ANSWERS and clause in ("да","нет"):
            key,value=asked,clause=="да"
        elif re.fullmatch(r"со? (?:ссылками(?: на источники)?|источниками)",clause):
            key,value="cite",True
        elif clause=="без ссылок на источники":
            key,value="cite",False
        elif (key:=classify(clause)) in ("cite","emoji"):
            value=STYLE_ANSWERS[key][0]
        elif re.fullmatch(EXCEPTIONS["cite"],clause):
            key,value="cite",False
        elif re.fullmatch(EXCEPTIONS["emoji"],clause):
            key,value="emoji",True
        else:
            return {}
        if key in choices and choices[key]!=value:
            return {}
        choices[key]=value
    return choices


def style_answers(chain):
    """Rebuild from owner replies in order. Never learn from a yes/no answer."""
    choices={}

    def correct(note,*,revision=False):
        if revision and (updates:=format_reply("",note)):
            choices.update(updates)
            return
        # A quoted example or a request for verbatim copy is not a new binary choice.
        if "emoji" in choices and (PICTOGRAPH.search(note) or re.search(
                r"(?i)\b(?:дословно|без изменений|сохрани оригинал)\b",note)):
            choices.pop("emoji")
        if re.search(r'[«»"“”]',note):
            return
        for clause in re.split(r"[,;.!\n]+",note):
            clause=re.sub(r"(?i)^(?:теперь |в этот раз )?(?:(?:напиши|сделай|давай) )?(?=без |с )",
                          "",clause.strip())
            explicit=classify(clause)
            for key in choices:
                if explicit==key:
                    choices[key]=STYLE_ANSWERS[key][0]
                elif re.fullmatch(EXCEPTIONS[key],clause.strip(),re.I):
                    choices[key]=not STYLE_ANSWERS[key][0]

    previous=[]
    for row in chain:
        if row.get("replaced_brief"):
            choices.clear()
        if row.get("revision"):
            correct(row["revision"],revision=True)
        answers=row.get("answers",[])
        start=len(previous) if row.get("retry_of") and answers[:len(previous)]==previous else 0
        origins=row.get("answer_origins",{})
        for index,(question,reply) in enumerate(answers[start:],start):
            original=origins.get(str(index),question)
            key=question_key(original).removeprefix("style.")
            updates=format_reply(original,reply)
            if key in updates:
                choices.update(updates)
            else:
                choices.pop(key,None)
                correct(reply)
        previous=answers
    return choices


def style_context(choices,revision=""):
    # project_brief already includes the current revision verbatim.
    literal=revision.casefold().strip(" .!…")
    rules=[STYLE_ANSWERS[key][1+value] for key,value in choices.items()]
    rules=[rule for rule in rules if rule.casefold().strip(" .!…")!=literal]
    if not rules:return ""
    return "\nОтветы владельца о формате этого текста важнее общих предпочтений. " + " ".join(rules)


LINK=re.compile(r"(?i)\b(?:https?://|www\.)\S+")


def material_issue(run,text):
    # A required emoji belongs in the final answer, not in every fragment.
    if run.get("style_choices",{}).get("emoji") is False and PICTOGRAPH.search(text):
        return "Убери эмодзи по ответу владельца, сохрани слова и факты."
    if run.get("style_choices",{}).get("cite") is False and LINK.search(text):
        return "Убери ссылки по ответу владельца, сохрани слова и факты."
    return ""


def final_issue(run):
    if issue:=material_issue(run,run["result"]):
        return issue
    requested=run.get("style_choices",{}).get("emoji")
    if requested is True:
        if not PICTOGRAPH.search(run["result"]):
            return "По ответу владельца добавь эмодзи, сохрани слова и факты."
        # A decorative icon should not leave a sentence hanging after a conjunction.
        if not re.search(r"(?i)\b(?:замен\w*|ребус\w*|дословно|вместо слов\w*)\b",run.get("task","")):
            marked=PICTOGRAPH.sub("\uFFFC",run["result"])
            if re.search(r"(?i)\b[а-яё]{2,}[ \t]+(?:и|или)[ \t]+\uFFFC[\uFFFC\uFE0F\u200D \t]*(?=[.!?,;:\n]|$)",marked):
                return "Заверши фразу словами после союза. Поставь эмодзи после полной фразы."
        return ""
    if (requested is False or "emoji" in run.get("final_rules",[])) and PICTOGRAPH.search(run["result"]):
        return "Убери эмодзи из готового текста, сохрани слова и факты."
    return ""


@lru_cache(maxsize=1)
def manager():
    try:
        raw=SOURCE.read_bytes()
        digest=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        if digest!=BLOB:
            return None
        section=raw.decode().split("## Promotion Rules\n",1)[1].split("\n## ",1)[0]
        return int(re.search(r"require (\d+) distinct tasks",section)[1])
    except (OSError,ValueError,TypeError,IndexError):
        return None


def classify(note):
    text=re.sub(r"\s+"," ",note.casefold()).strip(" .!…")
    text=re.sub(r"^(?:(?:впредь|всегда|пожалуйста|давай|в следующий раз)[ ,]+)+","",text)
    # A full match excludes quoted source material, negated instructions,
    # contact details and time-limited exceptions like «только сегодня».
    return next((k for k,(pattern,_) in FAMILIES.items() if re.fullmatch(pattern,text)),None)


class OfficeRules:
    def __init__(self,db):
        self.db=db
        db.executescript("""
        CREATE TABLE IF NOT EXISTS lumo_skill_signals(
        topic TEXT, family TEXT, root TEXT, PRIMARY KEY(topic,family,root));
        CREATE TABLE IF NOT EXISTS lumo_skill_choices(
        topic TEXT, family TEXT, enabled INTEGER, PRIMARY KEY(topic,family));
        """)

    def observe(self,topic,root,note):
        if not manager() or topic not in TOPICS or not re.fullmatch('[a-f0-9]{32}',root):
            return
        family=classify(note)
        if family:
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO lumo_skill_signals VALUES(?,?,?)",(topic,family,root))

    def learned(self,topic=None):
        if not manager():
            return []
        rows=self.db.execute("""SELECT s.topic,s.family,count(*),coalesce(c.enabled,1)
         FROM lumo_skill_signals s LEFT JOIN lumo_skill_choices c
         ON s.topic=c.topic AND s.family=c.family WHERE (? IS NULL OR s.topic=?)
         GROUP BY s.topic,s.family HAVING count(*)>=? ORDER BY s.topic,s.family""",
         (topic,topic,manager()))
        return [dict(topic=t,scope=TOPICS[t],family=f,rule=FAMILIES[f][1],
                     enabled=bool(active),examples=n) for t,f,n,active in rows if t in TOPICS and f in FAMILIES]

    def toggle(self,topic,family,enabled):
        if enabled not in ("0","1") or not any(x["family"]==family for x in self.learned(topic)):
            raise ValueError("Такого правила нет.")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO lumo_skill_choices VALUES(?,?,?)",(topic,family,int(enabled)))

    def guidance(self,run,role,method,*,final_text=False):
        assembling=final_text and role=="Координатор" and run.get("kind")=="text"
        if (role not in WRITERS and not assembling) or run.get("kind") not in TOPICS:
            return ""
        rules=[]
        for item in self.learned(run["kind"]):
            if not item["enabled"]:
                continue
            family=item["family"]
            choices=run.get("style_choices",{})
            if family in choices:
                if choices[family]!=STYLE_ANSWERS[family][0]:
                    continue
            elif overridden(family,run.get("task","")):
                continue
            rule=item["rule"]
            if assembling:run.setdefault("final_rules",[]).append(item["family"])
            if rule in method:
                continue
            rules.append(rule)
            applied=run.setdefault("applied_rules",[])
            target=dict(role=role,skill=PROFILES.get(role,"operations"),family=item["family"],rule=rule)
            if target not in applied:
                applied.append(target)
        if not rules:
            return ""
        return "\nПожелания к похожим задачам. Прямые требования текущей задачи важнее. " + " ".join(rules)+"\n"

    def status(self):
        return dict(manager="AutoSkill",ready=bool(manager()),threshold=manager(),
                    fixed=[dict(role=r,skill=PROFILES[r],available=bool(read_skill(PROFILES[r])[1]),rule=v)
                           for r,v in POLICIES.values()],learned=self.learned())
