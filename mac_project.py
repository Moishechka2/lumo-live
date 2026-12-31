"""Local author for the existing offline QuickJS host. Model code stays in the guest."""
import json
import re

from office import schema

LOCAL = re.compile(r"^\s*(?:код на (?:mac|маке)|проект на (?:mac|маке)|локальный код)\s*[:—-]\s*", re.I)
PROJECT = schema(
    title=None, summary=None, initial=None, actions=None, html=None, css=None,
    action=None, value=None, after=None,
    pending=["-", "Нужны внешние сервисы", "Реализована только часть задачи"],
)
PROJECT["properties"]["value"]["minLength"] = 0
EXPECT = schema(after=None)
TESTER = """Ты проверяющий. Независимо от автора вычисли результат первого нажатия кнопки по заданию, начальным данным и разметке.
Верни в after ТОЛЬКО значение, которое должно появиться на экране после одного нажатия и отсутствует до него. Подставь конкретные новые значения. Если меняется число или счёт, сохрани разделители из разметки. Строго одно значение без пояснений, подписей полей, кода и тегов. Если не можешь определить, верни прочерк -."""


def expectation(task, data):
    return LOCAL.sub("", task) + "\n" + json.dumps(
        {k: data[k] for k in ("initial", "html", "action", "value")}, ensure_ascii=False
    )

RULES = """Напиши полноценное локальное приложение. JSON без markdown. Текст интерфейса по-русски.
title — название, summary — одна конкретная фраза.
initial — строка с валидным JSON, начальные поля state без внешнего ключа state. Придумай осмысленные поля, необходимые именно этому приложению. Имена ключей в двойных кавычках. Числа храни как числа, не внутри текста.
actions — JavaScript внутри обработчика, БЕЗ объявления функции и без return. Переменные state, action, value, fields уже существуют. Изменяй свойства state напрямую. Для каждого action нужна своя ветка if. Не меняй сам state. action и value СТРОКИ. fields содержит строки из полей ввода по name. Нет DOM, window, storage, событий, таймеров, импортов или сети.
При необходимости отмены и полного сброса используй встроенные кнопки <button data-action="undo">Отменить</button> и <button data-action="reset">Сбросить</button>. Не пиши обработчики для undo и reset, их запускает движок. Каждой кнопке дай видимый текст.
html — одна HTML-разметка от <main> до </main> на все состояния. Это содержимое шаблонной строки JS, без внешних кавычек, без самого return. Дай экрану содержательный заголовок по задаче. Для вставок и условий используй ${выражение} только с полями из initial. Пользовательский текст выводи через safe(выражение). Обязательно полезная кнопка БЕЗ ввода на первом экране, меняющая текст. Кнопки только <button data-action="название" data-value="строка">Надпись</button>. При нажатии движок запускает actions и заново рисует html. Не используй onclick, script, style, a, img, iframe, URL, ввод паролей, платежи.
css — CSS без тегов для .app, main, кнопок, классов из html. Выразительный экран в стиле задачи, шрифты system-ui, контрастные цвета, крупные цифры, отступы. .app min-height:100vh, кнопки от 44px, hover и focus-visible, адаптивно от 390 до 1280 пикселей. Без эмодзи.
action — точный data-action основной кнопки, value — её data-value или пустая строка. after — ДОСЛОВНЫЙ новый видимый текст после нажатия этой кнопки, которого не было до. Сначала подставь точные данные в свой html после одного нажатия и скопируй ТОЛЬКО изменившееся значение без названия поля, кавычек, тегов и пояснений. Для числового значения начинай after с цифры. pending — прочерк - если сделано всё. Внешние действия недоступны."""

# Low-specificity defaults also apply to new inputs and rows added during revisions.
LAYOUT = """:where(.app, .app *) {min-width:0;overflow-wrap:anywhere}
:where(.app) {min-height:100vh}
:where(.app :has(> button + button), .app:has(> button + button)) {gap:.65rem}
:where(.app button, .app input, .app select) {min-height:44px;max-width:100%}
:where(.app button) {padding:.6em 1.15em;line-height:1.28}
:where(.app button:focus-visible) {outline:3px solid currentColor;outline-offset:3px}
:where(.app button + button) {margin-block-start:2px}
@media(max-width:600px){:where(.app, .app *) {flex-wrap:wrap}}
"""


def brief(task, previous=None, failure="", advice=()):
    text = "Задание\n" + LOCAL.sub("", task)
    if advice and not previous:
        text += "\nНеобязательные советы команды\n" + "\n".join(advice)
    if previous:
        text += ("\nСохрани возможности и названия полей состояния прежней версии. "
                 "Верни ВЕСЬ исправленный проект. Данные прежней версии\n"
                 + json.dumps(previous, ensure_ascii=False))
    if failure:
        text += "\nЛокальная проверка не пройдена. Исправь причину\n" + failure[:380]
        if previous and not previous.get("value"):
            text += ("\nУ основной кнопки нет data-value. value будет пустой строкой. "
                     "Убери проверку && value. Сравнивай только action.")
    return text


def project(data):
    initial = json.loads(data["initial"])
    field_defaults = {}
    if (isinstance(initial, dict) and "state" in initial
            and set(initial) <= {"state", "fields"} and not re.search(
                r"""\bstate\s*(?:\.\s*(?:state|fields)\b|\[\s*['"](?:state|fields)['"])""",
                data["actions"] + data["html"])):
        field_defaults = initial.get("fields", {})
        initial = initial["state"]
    for fields in (initial,field_defaults):
        if not isinstance(fields,dict) or set(fields) & {"__proto__", "constructor", "prototype", "__lumoUndo"}:
            raise ValueError("Начальные данные должны быть обычным объектом.")
    defaults = json.dumps(initial, ensure_ascii=False, allow_nan=False)
    template = data["html"].strip()
    if template.startswith("`") and template.endswith("`"):
        template = template[1:-1]
    # Accept only a bare, declared state key in its own interpolation. Do not
    # change expressions, action code, field values, or any of the host names.
    def expand(match):
        name = match[1] or match[2]
        if name not in initial or name in {"state", "action", "value", "fields", "safe"}:
            return match[0]
        return "${safe(state." + name + ")}"
    template = re.sub(r"\$\{\s*(?:safe\(\s*([A-Za-z_]\w*)\s*\)|([A-Za-z_]\w*))\s*\}", expand, template)
    seed = ("  fields = Object.assign(Object.create(null), "
            + json.dumps(field_defaults,ensure_ascii=False,allow_nan=False)
            + ", fields);\n") if field_defaults else ""
    actions = data["actions"].strip()
    if not re.search(r"state\s*[.\[]", actions) or "data-action=" not in template:
        raise ValueError("Нет изменения state или кнопок с data-action.")
    history = bool(re.search(r"""\bdata-action\s*=\s*['"]undo['"]""", template))
    code = (
        "function view(state, action, value, fields) {\n"
        "  const defaults = " + defaults + ";\n"
        + seed +
        "  for (const k of Object.keys(defaults)) if (!(k in state)) state[k] = defaults[k];\n"
        "  const safe = x => String(x ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')"
        ".replaceAll('>', '&gt;').replaceAll('\"', '&quot;').replaceAll(\"'\", '&#39;');\n"
        "  const remember = " + json.dumps(history) + ";\n"
        "  const stack = remember && Array.isArray(state.__lumoUndo) ? state.__lumoUndo : [];\n"
        "  delete state.__lumoUndo;\n"
        "  const restore = saved => {for (const k of Object.keys(state)) delete state[k]; Object.assign(state, saved)};\n"
        "  if (action === 'undo') {if (stack.length) restore(JSON.parse(stack.pop()))}\n"
        "  else if (action !== 'init') {\n"
        "    const before = remember ? JSON.stringify(state) : '';\n"
        "    if (action === 'reset') restore(defaults);\n"
        "    else {\n      " + actions + "\n    }\n"
        "    if (remember && before !== JSON.stringify(state)) {\n"
        "      stack.push(before);\n"
        "      while (stack.length > 32 || JSON.stringify(stack).length > 120000) stack.shift();\n"
        "    }\n"
        "  }\n"
        "  if (remember) state.__lumoUndo = stack;\n"
        "  return `" + template + "`;\n}\n"
    )
    result = {k: data[k] for k in ("title", "summary", "css", "action", "value", "after", "pending")}
    result.update(code=code, css=LAYOUT+data["css"], question="")
    for key in ("value", "pending"):
        if result[key].strip() in {"-", "—", "–"}:
            result[key] = ""
    return result

