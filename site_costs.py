"""Reconcile explicit prices and edit one unambiguous price without rewriting copy."""
import re
from collections import Counter
from decimal import Decimal

NUMBER = r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d{1,2})?"
UNIT = r"(?:руб(?:ль|ля|лей)?\b|₽)"
PRICE = re.compile(rf"(?i)(?<!\w)(?<!\d[.,])(?P<num>{NUMBER})[ \u00a0\u202f]*{UNIT}")
DAY = re.compile(r"(?i)\b(понедельник|вторник|сред|четверг|пятниц|суббот|воскресень)(?:а|у|е|ы|и|ам|ям|ах)?\b")
SCOPE = re.compile(r"(?i)\b(?:без цен|не (?:пиши|упоминай|используй|указывай)|убери|исключи|пересчитай|замени|вместо|не более|бюджет|скидк|сравни|от \d|до \d)")
CHANGE = re.compile(
    rf"(?ix)\s*(?:в\s+[^,.\n]{{1,42}}?\s+)?(?:замени|поменяй|исправь|измени|подними|повысь|снизь)"
    rf"\s+(?:только\s+)?(?:(?:цену|стоимость|тариф|сумму)(?P<label>[^.!?,\n]{{0,90}}?)\s+)?"
    rf"(?:с\s+)?(?P<old>{NUMBER})\s*(?P<u>{UNIT})?\s+(?:на|до)\s+(?P<new>{NUMBER})\s*(?P<v>{UNIT})?"
    rf"[.! ]*(?:остальное\s+(?:сохрани|оставь)\s+без\s+изменений[.! ]*)?"
)


def amount(number):
    return Decimal(re.sub(r"\s+", "",number).replace(",", "."))


def prices(text):
    """Preserve weekday associations when a sentence names a single day per price."""
    last = 0
    for m in PRICE.finditer(text):
        before = re.split(r"[.!?;\n]",text[last:m.start()])[-1]
        days = DAY.findall(before)
        yield amount(m["num"]), days[-1].casefold() if len(days)==1 else "", m[0]
        last = m.end()


def price_issues(task, values):
    parts = [s for s in re.split(r"(?<=[.!?])\s+|\n+", task) if not SCOPE.search(s)]
    expected = list(prices("\n".join(parts)))
    if not expected:
        return []
    actual = list(prices("\n".join(values)))
    count = Counter(x for x,_,_ in actual)
    pairs = Counter((x,d) for x,d,_ in actual)
    issues = []
    for value,day,label in expected:
        if count[value] <= 0:
            issues.append(f"Восстанови в тексте раздела сумму {label} вместе с соответствующей позицией из задания.")
        elif day and pairs[value,day] <= 0:
            issues.append(f"Укажи перед суммой {label} верный день недели по заданию.")
        count[value] -= 1
        pairs[value,day] -= 1
    return issues


def schedule_copy(task, headings):
    """Retain an explicit schedule sentence as a unit when it has a clear destination."""
    slots = [k for k,v in headings.items() if k.startswith("heading") and
             re.search(r"(?i)\b(?:расписани|график|занятия\b|мастер-классы\b)", v)]
    if len(slots) != 1:
        return {}
    key = slots[0].replace("heading", "body")
    if key in headings:
        return {}
    sentences = []
    for part in re.split(r"(?<=[.!?])\s+|\n+",task):
        part = part.strip()
        if SCOPE.search(part) or re.search(r"(?i)\b(?:сделай|сайт|напиши|укажи|расскажи|добавь|нужно|пусть|создай|должн\w*|хочу|выведи|покажи|раздел)\b",part):
            continue
        prices_in_part = list(prices(part))
        if prices_in_part and all(day for _,day,_ in prices_in_part):
            sentences.append(part)
    if not sentences:
        return {}
    value = "\n\n".join(sentences)
    if len(value)>1200 or price_issues(task,[value]):
        return {}
    return {key:value}


def price_edit(project, request):
    match = CHANGE.fullmatch(request)
    if not match or not (match["u"] or match["v"]):
        return None
    old, new = amount(match["old"]), amount(match["new"])
    if old==new or len(match["new"])>20 or len(match["old"])>20:
        raise ValueError("Уточните новую сумму для замены.")
    spots = []
    for key,text in project.items():
        if key=="lead" or key.startswith("body"):
            for m in PRICE.finditer(text):
                if amount(m["num"])==old:
                    spots.append((key,m))
    if len(spots)!=1:
        raise ValueError("Старая цена не найдена или встречается несколько раз. Выберите конкретный текст в редакторе.")
    key, hit = spots[0]
    value = project[key]
    label = match['label'] or ''
    terms = [t for t in re.findall(r"(?i)[а-яёa-z]{4,}",label)
             if not re.match(r"(?i)(?:заняти|услуг|товар|лепк|урок|тариф|мастер|класс|раздел|обучени|одного)",t)]
    clause = re.split(r"[\n.;!?]|(?<=рублей) и |(?<=₽) и ",value[:hit.start()])[-1]
    near = clause + " " + project.get(key.replace("body","heading"),"")
    if terms and not any(t[:max(len(t)-2,4)].casefold() in near.casefold() for t in terms):
        raise ValueError("Позиция у этой цены отличается от указанной. Проверьте раздел в редакторе.")
    rendered = match["new"].strip()
    if not any(ch.isspace() for ch in rendered) and (sep := re.search(r"\s",hit["num"])):
        rendered = re.sub(r"(?<=\d)(?=(?:\d{3})+(?:[.,]|$))",sep[0],rendered)
    text = value[:hit.start("num")]+rendered+value[hit.end("num"):]
    if Counter(x for x,_,_ in prices(text)) != (Counter(x for x,_,_ in prices(value)) - Counter([old])) + Counter([new]):
        raise ValueError("Не удалось однозначно сверить цену.")
    return {key:text}
