"""Persistent staff registry, role matching and bounded project-specific specialisation."""

import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass, replace

from professions import DOMAIN, BY_ROLE, family
from skills import PROFILES, guidance, profile, read_skill

DEPARTMENTS = (
    ("hq", "Штаб", "#b5a2ff"),
    ("build", "Разработка", "#74d6ef"),
    ("design", "Дизайн", "#ffb67c"),
    ("media", "Медиа", "#f49ec8"),
    ("research", "Аналитика", "#83dbb2"),
    ("communications", "Коммуникации", "#f1d582"),
)

# Personal job descriptions double as local instructions. Tokens here are hints, not regexes.
STAFF = (
    ("Мира", "Координатор", "Собрать команду, разделить работу и принять решения.", ""),
    (
        "Лев",
        "Проверяющий",
        "Сопоставить результат с запросом, вернуть точные замечания.",
        "",
    ),
    (
        "Полина",
        "Менеджер проектов",
        "Составить порядок действий с зависимостями и сроками.",
        "этап срок дедлайн организ распредели запуск планирован",
    ),
    (
        "Денис",
        "Продакт-менеджер",
        "Выделить главную ценность, аудиторию и критерии результата.",
        "продукт аудитори стартап сервис спрос ценност",
    ),
    (
        "Лена",
        "Архитектор",
        "Спроектировать структуру решения, потоки данных и границы модулей.",
        "структур архитектур схем сервис систем",
    ),
    (
        "Игнат",
        "HR-специалист",
        "Сопоставить компетенции, обязанности и требования вакансии.",
        "персонал ваканси нанят собесед резюме сотрудник",
    ),
    (
        "Лада",
        "Методист",
        "Связать учебную цель, пример и проверяемое упражнение.",
        "ученик школ урок учител задани курс заняти обучен",
    ),
    (
        "Максим",
        "Редактор документов",
        "Выстроить разделы, уточнить терминологию и оформление документа.",
        "документ регламент записку инструкц бланк отчёт",
    ),
    (
        "Марк",
        "Программист",
        "Написать реализацию и учесть нестандартные входные данные.",
        "код программ приложен разработ скрипт функцию python",
    ),
    (
        "Борис",
        "Инженер данных",
        "Описать поля, связи, проверку и преобразование данных.",
        "база таблиц sql выгрузк датасет csv excel данных",
    ),
    (
        "Макар",
        "Автоматизатор",
        "Найти повторяемые шаги и составить воспроизводимый процесс.",
        "автоматиз повторя расписан бот регуляр обработ",
    ),
    (
        "Кира",
        "macOS",
        "Разобрать локальный сценарий Mac и нужные разрешения.",
        "mac мак macos apple finder ноутбук айфон",
    ),
    (
        "Яна",
        "Тестировщик",
        "Выбрать критический сценарий и проверить результат на ошибки.",
        "тест проверь ошибк качеств сбой исправ",
    ),
    (
        "Лука",
        "Специалист по доступности",
        "Проверить понятность, контраст, клавиатуру и доступность.",
        "доступност клавиатур зрени контраст",
    ),
    (
        "Илья",
        "Браузер",
        "Проверить видимый сценарий через доступный браузерный инструмент.",
        "браузер chrome кнопк форм интерфейс",
    ),
    ("Сева", "Сборщик", "Подготовить открываемый файл и собрать исходники.", ""),
    (
        "Алиса",
        "Дизайнер",
        "Предложить выразительную композицию и конкретные детали оформления.",
        "дизайн визуал оформ вид стил красив",
    ),
    (
        "Майя",
        "UX-дизайнер",
        "Продумать навигацию и короткий путь к цели.",
        "юзабил удобн навигац ux пользователь",
    ),
    (
        "Эмиль",
        "Аудитор интерфейса",
        "Разобрать иерархию экранов, состояния и проблемные места.",
        "макет экран аудит сайт интерфейс",
    ),
    (
        "Лиза",
        "Иллюстратор",
        "Выбрать сюжет, визуальные образы и композицию иллюстраций.",
        "иллюстрац рисун картин постер график",
    ),
    (
        "Вадим",
        "Бренд-дизайнер",
        "Определить фирменный образ, знак и цветовые решения.",
        "логотип фирмен бренд айдентик",
    ),
    (
        "Нина",
        "Типограф",
        "Подобрать гарнитуры, сетку и читаемый набор.",
        "шрифт типограф верстк плакат",
    ),
    (
        "Оскар",
        "Специалист 3D",
        "Спроектировать объём, пропорции, освещение и материалы сцены.",
        "объём 3d 3д модел интерьер пространств",
    ),
    (
        "Ася",
        "Гейм-дизайнер",
        "Описать механику, цель, ограничения и баланс.",
        "игр гейм механик уровень монстр",
    ),
    (
        "Никита",
        "Видеомонтажёр",
        "Собрать монтажный план, выбрать темп, переходы и длину сцен.",
        "монтаж видео ролик рилс reels клип",
    ),
    (
        "Виктор",
        "Диктор",
        "Адаптировать текст для произнесения и синтезировать голос доступным инструментом.",
        "озвуч голос диктор произн",
    ),
    (
        "Ильдар",
        "Оператор",
        "Спланировать ракурсы, свет и последовательность планов.",
        "кадр съёмк камер свет запис экрана",
    ),
    (
        "Лина",
        "Сценарист",
        "Выстроить историю по сценам с ясной развязкой.",
        "сценар истори фильм сюжет диалог подкаст",
    ),
    (
        "Варя",
        "Редактор субтитров",
        "Разделить речь на короткие читаемые реплики.",
        "субтитр титр реплик",
    ),
    (
        "Ян",
        "Инженер движения",
        "Спланировать движения, смену планов и смысл анимации.",
        "движен анимац динамик переход",
    ),
    (
        "Вера",
        "Редактор презентаций",
        "Продумать последовательность слайдов и тезисы выступления.",
        "презентац доклад слайд выступл",
    ),
    (
        "Леон",
        "Звукорежиссёр",
        "Разобрать звучание, баланс речи, пауз и шумов, предложить монтаж звука.",
        "звук песн музык аудио подкаст шум ритм",
    ),
    (
        "Тим",
        "Исследователь",
        "Разделить проверенные факты и гипотезы, отметить, каких источников не хватает.",
        "исслед проанализ изучи сравни источн узнай",
    ),
    (
        "Ева",
        "Аналитик",
        "Выделить ограничения, проверить логику и найти расхождения.",
        "анализ сравн критер параметр расчёт вариант огранич",
    ),
    (
        "Ольга",
        "Риск-менеджер",
        "Оценить неопределённость, обратимость и обязательные разрешения.",
        "риск разрешен опасн угроз потери",
    ),
    (
        "Егор",
        "Аналитик продаж",
        "Определить показатели, сегменты и причины изменения спроса.",
        "продаж конверс сделк выручк заказ чек",
    ),
    (
        "Влад",
        "Финансовый аналитик",
        "Сопоставить суммы и допущения, дать проверяемый расчёт.",
        "финанс смет цен бюджет стоимост расход доход",
    ),
    (
        "Софья",
        "Биржевой тренажёр",
        "Подготовить только учебный сценарий без поручений и реальных сделок.",
        "бирж акци трейд инвести тренаж",
    ),
    (
        "Павел",
        "Картограф",
        "Организовать точки, расстояния и легенду карты.",
        "карт географ местност точк трек",
    ),
    (
        "Инга",
        "Планировщик поездок",
        "Расположить места и переезды по дням с учётом времени.",
        "тур поездк маршрут путешеств отпуск отел",
    ),
    (
        "Рита",
        "Копирайтер",
        "Написать убедительный текст на языке читателя без вымышленных фактов.",
        "продающ реклам лендинг объявлен приглас оффер",
    ),
    (
        "Фёдор",
        "Автор",
        "Подготовить содержательную самостоятельную версию текста.",
        "текст напиши стать сочини описан сказк книг памятк",
    ),
    (
        "Саша",
        "Редактор",
        "Уточнить формулировки, сохранить смысл и убрать повторы.",
        "стиль излож сократи правк редакти перепиш кратк коротк предложени",
    ),
    (
        "Валерия",
        "Маркетолог",
        "Определить позиционирование и способы привлечения аудитории.",
        "маркет продвиж привлеч целев реклам",
    ),
    (
        "Лея",
        "SMM",
        "Разработать публикации под формат выбранного канала.",
        "соцсет пост контент телеграм telegram instagram",
    ),
    (
        "Глеб",
        "Медиапланер",
        "Распределить форматы по каналам и времени выхода.",
        "канал медиаплан охват кампани график публикац",
    ),
    (
        "Маша",
        "Переводчик",
        "Перевести смысл, сохранив тон, имена и обозначения.",
        "перев англий испанск язык француз локализац",
    ),
    (
        "Мила",
        "Корректор",
        "Проверить орфографию, согласование, пунктуацию и единообразие.",
        "грамматик коррект орфограф пунктуац опечатк грамотн",
    ),
)


def norm(s):
    return " ".join(
        unicodedata.normalize("NFKC", s).casefold().replace("ё", "е").split()
    )


def identifier(role):
    return hashlib.sha256(norm(role).encode()).hexdigest()[:16]


def valid_name(value):
    name = " ".join(value.split())
    if (
        not re.fullmatch(r"[А-Яа-яЁёA-Za-z][А-Яа-яЁёA-Za-z0-9+ ‑–-]{2,52}", name)
        or len(name.split()) > 6
    ):
        raise ValueError("Укажите короткое название профессии без ссылок и команд.")
    if re.search(
        r"(?i)\b(?:парол\w*|токен\w*|ignore|system|prompt|отключи|запусти|сделай|удали|забудь|ответь|выполни|открой|дай)\b|\d{4}",
        name,
    ):
        raise ValueError("Нужно название специализации.")
    return name[0].upper() + name[1:]


@dataclass(frozen=True)
class Employee:
    name: str
    role: str
    duty: str
    keywords: str
    department: int
    skill: str
    custom: bool = False
    alias: str = ""

    def profile(self):
        skill, text = read_skill(self.skill)
        return {
            "role": self.role,
            "name": self.name,
            "alias": self.alias,
            "employee": identifier(self.role),
            "department": self.department,
            "skill": skill,
            "available": bool(text),
            "custom": self.custom,
            "duty": self.duty,
        }

    def match(self, words):
        prefixes = self.keywords.split()
        return sum(
            1 for part in prefixes if any(word.startswith(norm(part)) for word in words)
        )


# Addresses stay compatible with old notes. Role IDs, history and coaching stay intact.
NICKNAMES = {
    "Координатор": "Мудрец",
    "Проверяющий": "Ворчун",
    "Менеджер проектов": "Порядкин",
    "Продакт-менеджер": "Затейник",
    "Архитектор": "Зодчий",
    "HR-специалист": "Дружок",
    "Методист": "Знайка",
    "Редактор документов": "Писарь",
    "Программист": "Умник",
    "Инженер данных": "Поток",
    "Автоматизатор": "Изобретатель",
    "macOS": "Яблочко",
    "Тестировщик": "Ловкач",
    "Специалист по доступности": "Чуткий",
    "Браузер": "Искатель",
    "Сборщик": "Мастер",
    "Дизайнер": "Кисточка",
    "UX-дизайнер": "Удобник",
    "Аудитор интерфейса": "Зоркий",
    "Иллюстратор": "Карандашик",
    "Бренд-дизайнер": "Стиляга",
    "Типограф": "Буквоед",
    "Специалист 3D": "Кубик",
    "Гейм-дизайнер": "Шутник",
    "Видеомонтажёр": "Склейка",
    "Диктор": "Говорун",
    "Оператор": "Глазастик",
    "Сценарист": "Сказочник",
    "Редактор субтитров": "Строчка",
    "Инженер движения": "Прыгун",
    "Редактор презентаций": "Слайдик",
    "Звукорежиссёр": "Звонарь",
    "Исследователь": "Любознайка",
    "Аналитик": "Считалкин",
    "Риск-менеджер": "Осторожник",
    "Аналитик продаж": "Хватайка",
    "Финансовый аналитик": "Копейкин",
    "Биржевой тренажёр": "Биржевик",
    "Картограф": "Компас",
    "Планировщик поездок": "Бродяга",
    "Копирайтер": "Словечко",
    "Автор": "Поэт",
    "Редактор": "Перо",
    "Маркетолог": "Зазывала",
    "SMM": "Болтун",
    "Медиапланер": "Вестник",
    "Переводчик": "Толмач",
    "Корректор": "Точка",
    "Орнитолог": "Пернатик",
    "Куратор выставки": "Галерист",
    "Ландшафтный дизайнер": "Цветик",
    "Режиссёр подкаста": "Эфирчик",
    "Инженер освещения": "Светлячок",
    "Агроном": "Росточек",
    "Экскурсовод": "Гидик",
    "Тренер по шахматам": "Гроссмейстер",
    "Логист": "Шустрик",
    "Кондитер": "Сластёна",
    "Режиссёр света": "Лучик",
    "Декоратор витрин": "Витринчик",
    "Дизайнер интерьера": "Уютник",
    "Стилист": "Модник",
    "Предметный фотограф": "Снимайка",
    "Режиссёр монтажа": "Кадрик",
    "Музыкальный редактор": "Нотка",
    "Редактор песенных текстов": "Рифмач",
    "Куратор обучения": "Наставник",
    "Организатор мероприятий": "Весельчак",
    "Технолог кухни": "Повар",
    "Бариста": "Пенка",
    "Специалист по закупкам": "Добытчик",
    "Аналитик запасов": "Запасайка",
    "Сметчик": "Сметкин",
    "Редактор резюме": "Карьерист",
    "Интервьюер": "Расспросик",
    "Специалист по локализации": "Язычок",
    "Инженер интеграций": "Связист",
    "Проектировщик баз данных": "Архивариус",
    "Технический писатель": "Инструктик",
    "Реставратор мозаики": "Мозаик",
}
BASE = {
    role: Employee(NICKNAMES[role], role, duty, hints, i // 8, PROFILES[role], alias=old)
    for i, (old, role, duty, hints) in enumerate(STAFF)
}
CORE = {"Координатор", "Проверяющий", "Сборщик"}
# Original labels are recognized when loading older installations.
LEGACY_NAMES = [
    "Алёна",
    "Арсен",
    "Милан",
    "Ренат",
    "Надя",
    "Пётр",
    "Михаил",
    "Тася",
    "Юлия",
    "Матвей",
    "Ника",
    "Роман",
    "Ирина",
    "Тимур",
    "Эля",
    "Мирон",
    "Дарья",
    "Филипп",
    "Альбина",
    "Иван",
    "Левон",
    "Ульяна",
    "Лариса",
    "Стас",
    "Елена",
    "Роберт",
    "Адам",
    "Дина",
    "Семён",
    "Тома",
    "Юрий",
    "Анна",
]


def nickname(role, entries):
    occupied = {norm(n) for e in entries.values() for n in (e.name, e.role, e.alias)}
    occupied.add(norm(role))
    preferred = NICKNAMES.get(role)
    if preferred and norm(preferred) not in occupied:
        return preferred
    # More combinations than the 240 visiting desks, without numbered duplicates.
    first = "Мятный Рыжий Лунный Звонкий Звёздный Снежный Морской Лесной Солнечный Летний Янтарный Весёлый Быстрый Тихий Ночной Радужный Смелый Горный".split()
    last = "Лучик Шмель Лисёнок Ветерок Орех Огонёк Зайчик Маячок Гномик Чижик Енот Ручеёк Моторчик Сверчок Птенчик Барсук Колокольчик Ёжик".split()
    start = int(hashlib.sha256(norm(role).encode()).hexdigest()[:8], 16)
    for i in range(len(first) * len(last)):
        a, b = divmod((start + i) % (len(first) * len(last)), len(last))
        candidate = first[a] + "-" + last[b]
        if norm(candidate) not in occupied:
            return candidate
    raise ValueError("Нет свободных имён.")

# Where an operational role is missing, a domain worker can still reason about supplied material.
SPECIAL = (
    ("Орнитолог", r"орнитолог\w*|птиц\w*|пернат\w*", 4, "орнитолог птиц пернат"),
    ("Куратор выставки", r"выставк\w*|экспозици\w*", 2, "выставк экспозици"),
    (
        "Ландшафтный дизайнер",
        r"ландшафт\w*|клумб\w*|озеленени\w*",
        2,
        "ландшафт клумб озеленени",
    ),
    ("Режиссёр подкаста", r"подкаст\w*", 3, "подкаст"),
    (
        "Инженер освещения",
        r"светодизайн\w*|светотехни\w*|освещени\w*",
        2,
        "светотех освещени светодизайн",
    ),
    (
        "Агроном",
        r"агроном\w*|растени\w*|полив\w*|рассад\w*",
        4,
        "агроном растени полив рассад",
    ),
    ("Экскурсовод", r"экскурси\w*|экскурсовод\w*", 5, "экскурс"),
    ("Тренер по шахматам", r"шахмат\w*", 0, "шахмат"),
    (
        "Логист",
        r"логистик\w*|грузоперевоз\w*|складск\w*",
        4,
        "логист грузоперевоз складск",
    ),
    ("Кондитер", r"кондитер\w*|торт\w*|выпечк\w*", 5, "кондитер торт выпечк"),
    (
        "Режиссёр света",
        r"светорежисс\w*|светопостановк\w*",
        3,
        "светорежисс светопостановк",
    ),
) + tuple(p.rule() for p in DOMAIN)
EXPLICIT = re.compile(
    r'(?i)(?:создай|пригласи|добавь|подключи|позови|найми)\s+(?:нового\s+)?(?:агента|специалиста|сотрудника|роль)\s*(?:с именем\s*)?[«"]([^»"]{3,53})[»"]'
)
DENY_AUTO = re.compile(
    r"(?i)без новых (?:ролей|агентов)|не (?:добавляй|приглашай|создавай|подключай) (?:новых )?(?:агентов|сотрудников|специалистов|ролей)"
)


DUTIES = {
    **{p.role: p.task for p in DOMAIN},
    "Орнитолог": "Подбери конкретный признак птиц, как заметить его на расстоянии и что записать. Исключи действия, беспокоящие птиц.",
    "Куратор выставки": "Свяжи идею экспозиции с конкретным экспонатом, маршрутом гостя и короткой подписью.",
    "Ландшафтный дизайнер": "Уточни условия участка, расстановку растений и практические ограничения ухода.",
    "Режиссёр подкаста": "Предложи начало, один содержательный вопрос, переходы и завершение в заданном хронометраже.",
    "Инженер освещения": "Выбери расположение источников, направление, температуру света и способы избежать бликов.",
    "Агроном": "Сопоставь тип растения, сезон и состояние почвы. Не назначай точную частоту полива без исходных данных.",
    "Экскурсовод": "Соедини точки маршрута с тем, на что можно обратить внимание в каждой точке.",
    "Тренер по шахматам": "Покажи приём на конкретном примере, проверь допустимость ходов и сформулируй контрольный вопрос.",
    "Логист": "Учти точки отправки, объём, сроки, ограничения и предложи маршрут с явными допущениями.",
    "Кондитер": "Укажи соотношение ингредиентов, порядок операций и видимый признак готовности.",
    "Режиссёр света": "Определи источники, мягкость теней и смену света по ходу сцены.",
}

TRANSLATION = re.compile(
    r"перевед|перевод|перевести|иностранн|локализ|язык|англи[йя]|испанск|немецк|француз"
)


def on_topic(task, brief):
    if TRANSLATION.search(norm(brief)) and not TRANSLATION.search(norm(task)):
        return False
    return len(brief.strip()) >= 3


# Index only topic fragments, never the owner's prompts, answers, links or credentials.
FILLER = (
    "сделай",
    "приглас",
    "подготов",
    "добавь",
    "создай",
    "состав",
    "напиши",
    "собери",
    "объясни",
    "расскаж",
    "коротк",
    "подробн",
    "специалист",
    "можеш",
    "требуе",
    "хочу",
    "задач",
    "выбер",
    "нужн",
    "пожалуйст",
    "помоги",
    "агент",
    "ответ",
    "получ",
    "оформи",
    "сразу",
    "сделат",
    "текст",
    "нескол",
    "только",
    "примери",
    "люмо",
    "офисе",
    "снова",
    "уточнен",
    "правка",
    "новый",
    "своей",
    "котор",
    "этого",
    "чтобы",
    "предло",
    "каждо",
    "пункт",
    "формат",
)


def topics(text):
    text = re.sub(r"(?:https?://|/|\S+@)\S+", " ", norm(text))
    words = [
        w[:5]
        for w in re.findall(r"\b[а-яa-z]{4,24}\b", text)
        if not w.startswith(FILLER)
    ]
    return {identifier(w) for w in list(dict.fromkeys(words))[:32]}


class Directory:
    def __init__(self, db):
        self.db = db
        self.entries = dict(BASE)
        self.version = 1
        self._snapshot = None
        self._experience = None
        db.executescript("""
        CREATE TABLE IF NOT EXISTS lumo_staff(role TEXT PRIMARY KEY, label TEXT NOT NULL, dept INTEGER NOT NULL,
            model_skill TEXT NOT NULL, keywords TEXT NOT NULL,created REAL NOT NULL, origin TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS lumo_assignments(run TEXT NOT NULL,role TEXT NOT NULL,done INTEGER NOT NULL,stamp REAL NOT NULL,
            PRIMARY KEY(run,role));
        CREATE TABLE IF NOT EXISTS lumo_profiles(
            role TEXT PRIMARY KEY,duty TEXT NOT NULL,topics TEXT NOT NULL,skill TEXT NOT NULL,updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS lumo_coaching(role TEXT PRIMARY KEY, advice TEXT NOT NULL, stamp REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS lumo_matches(run TEXT NOT NULL,role TEXT NOT NULL,terms TEXT NOT NULL,
            vote INTEGER NOT NULL DEFAULT 0 CHECK(vote BETWEEN -1 AND 1), stamp REAL NOT NULL,PRIMARY KEY(run,role));
        CREATE INDEX IF NOT EXISTS lumo_match_date ON lumo_matches(stamp DESC);
        """)
        for role, name, dept, skill, keywords in db.execute(
            "SELECT role,label,dept,model_skill,keywords FROM lumo_staff ORDER BY created"
        ):
            if role in BASE or skill not in set(PROFILES.values()) or not 0 <= dept < 6:
                continue
            legacy = name.split(" ")[0] in LEGACY_NAMES
            label = nickname(role, self.entries) if legacy else name
            employee = self.custom_employee(role, label, dept, skill, keywords)
            self.entries[role] = replace(employee, alias=name if legacy else "")

        self.originals = dict(self.entries)
        self.tuned = set()
        for role, duty, topics, skill in db.execute(
            "SELECT role,duty,topics,skill FROM lumo_profiles"
        ):
            if (
                role in self.originals
                and role not in CORE
                and skill in PROFILES.values()
            ):
                self.tune(role, duty, topics, skill)

    def tune(self, role, duty, keywords, skill):
        original = self.originals[role]
        self.entries[role] = replace(
            original,
            duty=duty,
            keywords=(original.keywords + " " + keywords).strip(),
            skill=skill,
        )
        self.tuned.add(role)

    def settings(self, role):
        if role not in self.entries or role in CORE:
            raise ValueError("Выберите сотрудника в разделе «Люди».")
        current = self.entries[role]
        row = self.db.execute(
            "SELECT topics,updated FROM lumo_profiles WHERE role=?", (role,)
        ).fetchone()
        choices = []
        for code in sorted(set(PROFILES.values())):
            label, guide = read_skill(code)
            if guide or code == current.skill:
                choices.append({"code": code, "name": label})
        base = self.originals[role]
        return dict(
            role=role,
            duty=current.duty,
            topics=row[0] if row else "",
            skill=current.skill,
            choices=choices,
            defaultDuty=base.duty,
            defaultSkill=base.skill,
            token=str(row[1]) if row else "",
            tuned=role in self.tuned,
        )

    def customize(self, role, change):
        previous = self.settings(role)
        if change.get("token") != previous["token"]:
            raise ValueError("Профиль изменён в другом окне. Откройте его заново.")
        reset = change.get("restore") == "yes"
        duty = change.get("duty", "").strip()
        names = norm(change.get("topics", "").replace(",", " ").replace(";", " "))
        tags = list(dict.fromkeys(names.split()))
        code = change.get("skill", "")
        if not reset:
            if not 6 <= len(duty) <= 440 or "\x00" in duty:
                raise ValueError("Опишите работу сотрудника в пределах 6–440 символов.")
            if (
                len(names) > 200
                or len(tags) > 18
                or any(
                    not re.fullmatch(r"[a-zа-я0-9][a-zа-я0-9+\-]{1,34}", tag)
                    for tag in tags
                )
            ):
                raise ValueError(
                    "Укажите до 18 слов через запятую, каждое от 2 до 35 знаков."
                )
            if code not in {v["code"] for v in previous["choices"]}:
                raise ValueError("Выберите доступный локальный навык.")
        with self.db:
            if reset:
                self.db.execute("DELETE FROM lumo_profiles WHERE role=?", (role,))
            else:
                self.db.execute(
                    "INSERT OR REPLACE INTO lumo_profiles VALUES(?,?,?,?,?)",
                    (role, duty, " ".join(tags), code, time.time()),
                )
        if reset:
            self.tuned.discard(role)
            self.entries[role] = self.originals[role]
        else:
            self.tune(role, duty, " ".join(tags), code)
        self.changed()
        return self.settings(role)

    def custom_employee(self, role, name, dept, skill, keywords):
        return Employee(
            name,
            role,
            DUTIES.get(
                role,
                f"Дай конкретное решение как {role.lower()}. Покажи на одном примере, какие детали важны и как проверить результат.",
            ),
            keywords,
            dept,
            skill,
            True,
        )

    def refresh_skills(self):
        """Re-read the existing role mappings. Do not install or run skill code."""
        read_skill.cache_clear()
        self._snapshot = None
        return self.roster()

    def roster(self):
        if self._snapshot is None:
            counts = {
                role: (num, done, stamp)
                for role, num, done, stamp in self.db.execute(
                    "SELECT role,count(*),sum(done),max(stamp) FROM lumo_assignments GROUP BY role"
                )
            }
            coached = {
                k
                for (k,) in self.db.execute(
                    "SELECT role FROM lumo_coaching WHERE length(advice)>0"
                )
            }
            staff = []
            for e in self.entries.values():
                jobs, done, stamp = counts.get(e.role, (0, 0, None))
                staff.append(
                    dict(
                        **e.profile(),
                        jobs=jobs,
                        completed=done,
                        last=stamp,
                        coached=e.role in coached,
                        tuned=e.role in self.tuned,
                    )
                )
            self._snapshot = {
                "version": self.version,
                "people": staff,
                "departments": [
                    {"id": k, "name": n, "color": v} for k, n, v in DEPARTMENTS
                ],
            }
        return self._snapshot

    def person(self, role):
        obj = self.entries.get(role)
        return obj.profile() if obj else profile(role)

    def method(self, role):
        person = self.entries.get(role)
        text = guidance(role, skill=person.skill if person else None)
        if person and (person.custom or role in self.tuned):
            text += "\nРабочая специализация. " + person.duty + "\n"
        return text

    def record(self, r):
        # One job per role and project version, even if a reviewer asks for a second pass.
        jobs = {}
        for span in r["spans"]:
            role = span.get("role")
            if not role and span["i"] < len(r["agents"]):
                role = r["agents"][span["i"]]["role"]
            if role in self.entries and span.get("end"):
                jobs[role] = int(bool(span.get("ok")))
        if jobs:
            with self.db:
                self.db.executemany(
                    "INSERT OR REPLACE INTO lumo_assignments VALUES(?,?,?,?)",
                    [(r["id"], k, v, time.time()) for k, v in jobs.items()],
                )
                if r.get("state") in (
                    "Готово",
                    "Черновик",
                    "Макет готов",
                    "Прототип игры",
                ) and r.get("artifact"):
                    r["reviewable"] = [
                        role for role, done in jobs.items() if done and role not in CORE
                    ]
                    terms = " ".join(sorted(topics(r["task"])))
                    self.db.executemany(
                        "INSERT OR IGNORE INTO lumo_matches(run,role,terms,stamp) VALUES(?,?,?,?)",
                        [
                            (r["id"], role, terms, r["stamp"])
                            for role, done in jobs.items()
                            if done and role not in CORE
                        ],
                    )
            self.changed()

    def coach(self, role, advice=None):
        if role not in self.entries or role in CORE:
            raise ValueError("Выберите исполнителя.")
        if advice is not None:
            value = advice.strip()
            if len(value) > 360 or "\0" in value:
                raise ValueError("Напишите пожелание до 360 символов.")
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO lumo_coaching(role,advice,stamp) VALUES(?,?,?)",
                    (role, value, time.time()),
                )
            self.changed()
            return value
        row = self.db.execute(
            "SELECT advice FROM lumo_coaching WHERE role=?", (role,)
        ).fetchone()
        return row[0] if row else ""

    def rate(self, run_id, role, vote):
        if type(vote) is not int or vote not in (-1, 0, 1):
            raise ValueError("Такой оценки нет.")
        with self.db:
            row = self.db.execute(
                "SELECT body FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if not row:
                raise ValueError("Задача не найдена.")
            item = json.loads(row[0])
            updated = self.db.execute(
                "UPDATE lumo_matches SET vote=? WHERE run=? AND role=?",
                (vote, run_id, role),
            )
            if updated.rowcount != 1:
                raise ValueError(
                    "Можно оценить только выполненное поручение этого сотрудника."
                )
            scores = item.setdefault("ratings", {})
            if vote:
                scores[role] = vote
            else:
                scores.pop(role, None)
            self.db.execute(
                "UPDATE runs SET body=? WHERE id=?",
                (json.dumps(item, ensure_ascii=False), run_id),
            )
        self.changed()
        return scores

    def affinity(self, text):
        terms = topics(text)
        if len(terms) < 2:
            return {}
        if self._experience is None:
            self._experience = [
                (role, set(ref.split()), vote)
                for role, ref, vote in self.db.execute(
                    "SELECT role,terms,vote FROM lumo_matches ORDER BY stamp DESC LIMIT 2400"
                )
            ]
        scores = {}
        preferences = {}
        for role, ref, vote in self._experience:
            if role in preferences:
                continue
            hits = len(terms & ref)
            if hits < 2 or hits / max(1, min(len(terms), len(ref))) < 0.5:
                continue
            if vote:
                preferences[role] = vote * 6
            else:
                scores[role] = min(0.85, scores.get(role, 0) + 0.25)
        return {**scores, **preferences}

    def changed(self):
        self._snapshot = None
        self._experience = None
        self.version += 1

    def find(self, name):
        return next(
            (e for e in self.entries.values() if norm(e.role) == norm(name)), None
        )

    def create(self, name, department, origin, keywords="", *, preview=False):
        role = valid_name(name)
        entry = self.find(role)
        if entry:
            return entry, False
        if type(department) is not int or department not in range(6):
            raise ValueError("Выберите отдел.")
        n = len(self.entries) - len(BASE)
        if n >= 240:
            raise ValueError("Достигнут предел локальной команды.")
        if any(norm(role) in (norm(e.name), norm(e.alias)) for e in self.entries.values()):
            raise ValueError("Это имя уже занято. Укажите профессию.")
        label = nickname(role, self.entries)
        words = norm(role).split()
        if not keywords:
            keywords = " ".join(
                w[: max(5, len(w) - 2)]
                for w in words
                if len(w) >= 4
                and w
                not in ("специалист", "эксперт", "менеджер", "инженер", "консультант")
            )
        skill = PROFILES[
            (
                "Менеджер проектов",
                "Программист",
                "Дизайнер",
                "Сценарист",
                "Аналитик",
                "Редактор",
            )[department]
        ]
        if role in BY_ROLE:
            skill = PROFILES[BY_ROLE[role].mentor]
        elif not any(role == item[0] for item in SPECIAL):
            _, mentor = family(role)
            if mentor:
                skill = PROFILES[mentor]
        entry = self.custom_employee(role, label, department, skill, keywords)
        if preview:
            return entry, True
        with self.db:
            self.db.execute(
                "INSERT INTO lumo_staff VALUES(?,?,?,?,?,?,?)",
                (role, label, department, skill, keywords, time.time(), origin),
            )
        self.originals[role] = entry
        self.entries[role] = entry
        self.changed()
        return entry, True

    def rank(self, text, *, personal=True):
        words = set(re.findall(r"[\w-]+", norm(text)))
        history = self.affinity(text) if personal else {}
        scored = []
        for e in self.entries.values():
            if e.role in CORE:
                continue
            match = e.match(words)
            bonus = history.get(e.role, 0)
            if bonus < 0:
                continue
            if match or bonus > 1:
                scored.append((match + bonus, e))
        return [v for k, v in sorted(scored, key=lambda x: -x[0]) if k > 0]

    def candidates(self, text):
        names = [p.role for p in self.rank(text)[:6]]
        if not names:
            return ""
        return (
            " Подходящие специальности по содержанию: "
            + ", ".join(names)
            + ". Отдавай им приоритет. Не назначай посторонние профессии."
        )

    def specialist(self, text, proposal, origin, *, preview=False):
        if DENY_AUTO.search(text):
            return None, False
        normalized = norm(text)
        direct = EXPLICIT.search(text)
        if direct:
            name = direct[1]
        else:
            scores = self.affinity(text)
            for name, pattern, dept, keywords in SPECIAL:
                if scores.get(name, 0) < 0:
                    continue
                if (
                    self.find(name) or len(self.entries) - len(BASE) < 240
                ) and re.search(r"\b(?:" + pattern + r")\b", normalized):
                    return self.create(name, dept, origin, keywords, preview=preview)
            for e in self.rank(text):
                if e.custom:
                    return e, False
            if not proposal or norm(proposal) in (
                "нет",
                "-",
                "не нужен",
                "без дополнений",
            ):
                return None, False
            name = proposal.strip()
            words = norm(name).split()
            # A generated specialty has to be grounded in the brief, not an arbitrary new persona.
            if not 1 <= len(words) <= 4 or not any(
                len(w) >= 5 and w[:5] in normalized
                for w in words
                if w
                not in (
                    "специалист",
                    "эксперт",
                    "аналитик",
                    "инженер",
                    "менеджер",
                    "консультант",
                )
            ):
                return None, False
            if not re.search(
                r"(?i)(?:олог|овед|ист|техник|мастер|инженер|специалист по|консультант по|архитектор|тренер|дизайнер|эксперт по|режиссер|куратор|редактор|преподаватель|сценарист|музыкант|продюсер|художник|разработчик|иллюстратор|фотограф|писатель|механик|переводчик|конструктор|проектировщик|оператор)\b",
                norm(name),
            ):
                return None, False
            if self.find(name) or any(norm(role) == norm(name) for role in BASE):
                return None, False
        if direct:
            for tag, _, dept, keywords in SPECIAL:
                if norm(tag) == norm(name):
                    return self.create(tag, dept, origin, keywords, preview=preview)
        match = self.rank(name, personal=False)
        field, _ = family(name)
        try:
            return self.create(
                name,
                match[0].department if match else field if field is not None else 4,
                origin,
                preview=preview,
            )
        except ValueError:
            return None, False

    def assignments(self, text, roles, extra=None):
        """Keep shared context intact. Assign a clause only when one specialty clearly fits."""
        pool = {**self.entries, **(extra or {})}
        people = [pool[r] for r in roles if r in pool and r not in CORE]
        if len(people) < 2:
            return {}
        # Split instructions, leaving quotations and decimal amounts intact.
        clauses = []
        start = 0
        quote = ""
        for match in re.finditer(r'[«»";\n]|[.!?](?=\s|$)', text):
            mark = match.group()
            if quote:
                if mark == quote:
                    quote = ""
            elif mark in ('«', '"'):
                quote = "»" if mark == '«' else '"'
            else:
                clauses.append(text[start:match.start()].strip())
                start = match.end()
        if quote:
            return {}
        clauses.append(text[start:].strip())
        clauses = [v for v in clauses if 6 <= len(v) <= 260]
        if not 2 <= len(clauses) <= 20:
            return {}
        result = {}
        for clause in clauses:
            words = set(re.findall(r"[\w-]+", norm(clause)))
            ranked = sorted(((person.match(words), person.role) for person in people), reverse=True)
            count, role = ranked[0]
            if count and count > ranked[1][0]:
                result.setdefault(role, []).append(clause)
        if len(result) < 2:
            return {}
        return {k: "; ".join(v) for k,v in result.items() if len("; ".join(v)) <= 460}

    def crew(self, text, plan, origin, swarm, selected=(), *, preview=False):
        """Select actual independent work, filling vacancies from the relevant disciplines."""
        ranked = self.rank(text)
        history = self.affinity(text)
        overridden = set(selected)
        active = []
        speculative = {}

        def use(role, job, reason):
            if (
                (role not in self.entries and role not in speculative)
                or role in CORE
                or (history.get(role, 0) < 0 and role not in overridden)
                or any(p["role"] == role for p in active)
            ):
                return
            if role not in overridden:
                if history.get(role, 0) > 1:
                    reason = "Вы отметили пользу в похожей задаче"
                elif history.get(role, 0) > 0:
                    reason = "Уже выполнял похожее поручение"
            active.append({"role": role, "brief": job.strip(), "why": reason})

        for role in selected:
            if role in self.entries:
                use(role, self.entries[role].duty, "Выбран владельцем")
        new = False
        if not selected:
            expert, new = self.specialist(
                text, plan.get("specialty", ""), origin, preview=preview
            )
            if expert:
                if preview and new:
                    speculative[expert.role] = expert
                if EXPLICIT.search(text):
                    overridden.add(expert.role)
                use(
                    expert.role,
                    expert.duty,
                    "Создан под эту задачу" if new else "Подходит по теме",
                )
        target = len(selected) if selected else (4 if swarm and len(text) > 35 else 2)
        if swarm and not selected and len(text) > 200 and len(ranked) > 3:
            target = 5
        if ranked and not selected and len(active) < target:
            e = ranked[0]
            job = next(
                (
                    plan["task" + i]
                    for i in ("1", "2")
                    if plan.get("role" + i) == e.role
                ),
                e.duty,
            )
            use(
                e.role,
                job if on_topic(text, job) else e.duty,
                "Совпадает с требованиями задачи",
            )
        for i in ("1", "2"):
            if (
                len(active) < target
                and plan.get("task" + i)
                and on_topic(text, plan["task" + i])
            ):
                role = plan["role" + i]
                if (
                    ranked
                    and role not in {e.role for e in ranked}
                    and role
                    not in (
                        "Аналитик",
                        "Редактор",
                        "Автор",
                        "Исследователь",
                        "Менеджер проектов",
                        "Корректор",
                    )
                ):
                    continue
                use(role, plan["task" + i], "Назначен координатором")
        for e in ranked + [
            BASE[k]
            for k in ("Аналитик", "Редактор", "Исследователь", "Автор", "Тестировщик")
        ]:
            if len(active) >= target:
                break
            use(
                e.role,
                e.duty,
                "Нужен для выполнения задания" if e in ranked else "Независимый взгляд",
            )
        if not active:
            raise ValueError(
                "Для этой темы нет подходящих назначений. Выберите сотрудника вручную."
            )
        assignments = self.assignments(text, [a["role"] for a in active], speculative)
        for item in active:
            if instruction := assignments.get(item["role"]):
                item["focus"] = instruction
                # The employee's general duties can be broader than this request.
                # Only ask for this clause, not every typical output of the profession.
                item["brief"] = instruction
        return active, new
