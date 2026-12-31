"""Structured, versioned local pages. Only trusted templates generate markup."""

import hashlib
import html
import io
import json
import re
import zipfile
from pathlib import Path
from string import Template
from public_sources import PATTERNS, description, license_file, license_text, skeleton, unpack

TEMPLATES = Path(__file__).parent / "templates"
THEMES = {
    "лагуна": ("#117380", "#c1f6da"),
    "ночь": ("#1b1a3e", "#ebc6ff"),
    "песок": ("#833a24", "#ffe4a8"),
    "лес": ("#073f3c", "#d6f675"),
}
FIELDS = {
    "pairs": {"title": 36, "theme": 8, "pairs": 1},
    "reef": {"title": 34, "detail": 90, "count": 2, "theme": 8},
    "site": {"title": 120, "lead": 700, "theme": 8},
}


MAX_SECTIONS = 8


def section_count(project):
    return sum(bool(re.fullmatch(r"heading[1-9]", k)) for k in project)


class SectionListError(ValueError):
    """The author can resolve this by sending a corrected list of headings."""


def section_names(raw):
    """Keep punctuation and conjunctions inside quoted or marked headings."""
    lines = raw.lstrip().splitlines()
    if not lines:
        raise SectionListError("После «Разделы» нужны названия.")
    marker = re.compile(r"^(?:(\d{1,3})[.)]|[-–—•*])(?:\s+|$)(.*)$")
    quoted = re.compile(r'^(?:«([^»]+)»|"([^"]+)")[,;.]?$')
    headings = []
    numbered = False
    for line in lines:
        line = line.strip()
        item = marker.match(line)
        if item:
            number, title = item.groups()
            if (headings and numbered != bool(number)) or (
                number and int(number) != len(headings) + 1
            ):
                raise SectionListError("Проверьте нумерацию и порядок разделов.")
            numbered = bool(number)
            title = title.strip()
            match = quoted.fullmatch(title)
            if match:
                title = (match[1] or match[2]).strip()
            elif title.startswith(("«", '"')) or not title:
                raise SectionListError("Укажите одно полное название в каждой строке.")
            headings.append(title)
        elif not headings and quoted.fullmatch(line):
            for row in lines:
                match = quoted.fullmatch(row.strip())
                if not match:
                    break
                headings.append((match[1] or match[2]).strip())
            break
        elif not headings:
            listing = re.match(r'(?:«[^»]*»|"[^"]*"|[^.!?«"])*', line)[0]
            if line[len(listing) :].startswith(("«", '"')):
                raise SectionListError("Проверьте кавычки в названиях разделов.")
            tokens = re.split(r'(«[^»]*»|"[^"]*")', listing)
            for i, token in enumerate(tokens):
                if i % 2:
                    headings.append(token[1:-1].strip())
                else:
                    headings.extend(
                        v.strip() for v in re.split(r"[,;]|\bи\b", token) if v.strip()
                    )
            break
        else:
            break
    if not headings or not all(headings):
        raise SectionListError("Укажите непустые названия разделов.")
    return headings


def section_request(task):
    """Extract explicit section counts or lists, keeping the user's order."""
    numbers = {
        "один": 1,
        "одним": 1,
        "одного": 1,
        "два": 2,
        "двух": 2,
        "двумя": 2,
        "три": 3,
        "трех": 3,
        "тремя": 3,
        "четыре": 4,
        "четырех": 4,
        "четырьмя": 4,
        "пять": 5,
        "пяти": 5,
        "пятью": 5,
        "шесть": 6,
        "шести": 6,
        "шестью": 6,
        "семь": 7,
        "семи": 7,
        "семью": 7,
        "восемь": 8,
        "восьми": 8,
        "восемью": 8,
        "девять": 9,
        "десять": 10,
    }
    unquoted = re.sub(r'«[^»]*»|"[^"]*"', lambda match: "#" * len(match[0]), task)
    text = unquoted.casefold().replace("ё", "е")
    counts = re.findall(
        r"\b(\d+|" + "|".join(numbers) + r")\s+раздел(?:а|ов|ами|е|ах|ом)?\b", text
    )
    count = None
    if counts:
        value = counts[-1]
        count = numbers.get(value) if not value.isdigit() else int(value)
    names = []
    found = list(re.finditer(r"(?i)\bраздел(?:ы|а|ов|ами|ах|ом|е)?\s*:", unquoted))
    if found:
        names = section_names(task[found[-1].end() :])
        if count is not None and count != len(names):
            raise SectionListError(
                "Число разделов и список названий расходятся. Укажите итоговый список после слова «Разделы»."
            )
        count = len(names)
    if count is None:
        count = 3
    if not 1 <= count <= MAX_SECTIONS:
        raise ValueError(
            "Для этой страницы поддерживается от 1 до 8 разделов. Запрошенное число не реализовано."
        )
    if len({v.casefold() for v in names}) != len(names) or any(
        len(v) > 100 for v in names
    ):
        raise SectionListError("Нужны разные названия разделов до 100 символов каждое.")
    return count, names


def section_limits(count):
    return {
        f"{name}{i}": limit
        for i in range(1, count + 1)
        for name, limit in (("heading", 100), ("body", 1200))
    }


def apply_fields(kind, base, changes):
    """Only existing section pairs may be dropped from a new local version."""
    data = base.copy()
    for key, value in changes.items():
        if key == "references":
            raise ValueError("Нельзя менять данные источника в редакторе.")
        if kind=="site" and key=="pattern" and value=="":
            data.pop("pattern",None)
            continue
        if value is not None:
            data[key] = value
        elif (
            kind == "site"
            and key in base
            and re.fullmatch(r"(?:heading|body)[1-8]", key)
        ):
            del data[key]
        else:
            raise ValueError("Можно убрать только раздел целиком.")
    validate(kind, data)
    return data


def validate(kind, data):
    if kind=="site" and isinstance(data,dict) and "references" in data:
        unpack(data["references"])
        data={k:v for k,v in data.items() if k!="references"}
    if kind == "site" and isinstance(data, dict) and "pattern" in data:
        if not isinstance(data["pattern"], str) or data["pattern"] not in PATTERNS:
            raise ValueError("Выберите шаблон в библиотеке.")
        data = {k: v for k, v in data.items() if k != "pattern"}
    if kind == "site" and isinstance(data, dict) and "layout" in data:
        if data["layout"] not in ("список", "страницы"):
            raise ValueError("Выберите список или страницы.")
        data = {k: v for k, v in data.items() if k != "layout"}
    if kind == "site" and isinstance(data, dict) and "search" in data:
        if data["search"] not in ("да", "нет"):
            raise ValueError("Поиск по разделам можно включить или выключить.")
        data = {k: v for k, v in data.items() if k != "search"}
    if not isinstance(data, dict) or kind not in FIELDS:
        raise ValueError("Неверные поля проекта")
    limits = FIELDS[kind]
    if kind == "site":
        count = section_count(data)
        if not 1 <= count <= MAX_SECTIONS:
            raise ValueError("Неверное число разделов")
        limits = {**limits, **section_limits(count)}
    if data.keys() != limits.keys():
        raise ValueError("Неверные поля проекта")
    for key, limit in limits.items():
        value = data[key]
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > limit
            or re.search(r"[\x00-\x08\x0b-\x1f]", value)
        ):
            raise ValueError(
                f"Проверьте поле {key}. Допустимо от 1 до {limit} символов."
            )
    if data["theme"] not in THEMES and not (kind=="site" and data["theme"]=="терракот"):
        raise ValueError("Выберите доступную тему")
    if kind == "pairs" and data["pairs"] not in ("4", "6", "8"):
        raise ValueError("Поддерживаются 4, 6 и 8 пар")
    if kind == "reef" and not re.fullmatch(r"[1-9]|[12][0-9]|3[0-5]", data["count"]):
        raise ValueError("Укажите число рыбок от 1 до 35")
    if (
        kind == "site"
        and len({data[f"heading{i}"].strip().casefold() for i in range(1, count + 1)})
        != count
    ):
        raise ValueError("Нужны разные заголовки разделов")


def source_project(text):
    """Parse a plain text page without executing or paraphrasing the author's text."""
    lines = text.strip().replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines[0].startswith("# "):
        raise ValueError("Начните с заголовка страницы «# Название».")
    project = {"title": lines[0][2:].strip(), "theme": "лагуна", "search": "да"}
    key = "lead"
    count = 0
    current = []
    for line in lines[1:]:
        if line.startswith("## "):
            project[key] = "\n".join(current).strip()
            count += 1
            project[f"heading{count}"] = line[3:].strip()
            key = f"body{count}"
            current = []
        elif re.match(r"^#+(?:\s|$)", line):
            raise ValueError(
                "Используйте один заголовок # и заголовки разделов ## с пробелом."
            )
        else:
            current.append(line)
    project[key] = "\n".join(current).strip()
    if not project["lead"]:
        raise ValueError("После названия добавьте вступление перед первым разделом.")
    if not 1 <= count <= MAX_SECTIONS:
        raise ValueError(
            "Добавьте от 1 до 8 разделов. Каждый начинается со строки «## Заголовок»."
        )
    for n in range(1, count + 1):
        if not project[f"heading{n}"] or not project[f"body{n}"]:
            raise ValueError(
                f"Раздел {n} · нужен заголовок и текст на следующей строке."
            )
        for prefix, label, limit in (
            ("heading", "заголовке", 100),
            ("body", "тексте", 1200),
        ):
            size = len(project[f"{prefix}{n}"])
            if size > limit:
                raise ValueError(
                    f"Раздел {n} · в {label} {size} символов, допустимо до {limit}."
                )
    for field, label in (("title", "Название сайта"), ("lead", "Вступление")):
        limit = FIELDS["site"][field]
        if not 1 <= len(project[field]) <= limit:
            raise ValueError(f"{label} · нужно от 1 до {limit} символов.")
    validate("site", project)
    return project


def site_archive(data):
    """Export a reader as static linked files. Keep the saved version untouched."""
    validate("site", data)
    if data.get("layout") != "страницы":
        raise ValueError("Для экспорта выберите отдельные страницы в полях сайта.")
    count = section_count(data)
    original = (TEMPLATES / "reader.html").read_text()
    if "pattern" in data:
        original = apply_skeleton(original, data["pattern"], True)
    head, _ = original.split('<div id="home">', 1)
    head = head.replace('href="#home"', 'href="index.html"')
    # Build navigation before substituting text so literal user copy cannot become a link.
    escaped = {k: html.escape(v) for k, v in data.items()}
    files = {}
    for i in range(1, count + 1):
        title = escaped[f"heading{i}"]
        top = Template(
            head.replace(
                '<small id="position"></small>',
                f'<small id="position">{i} / {count}</small>',
            )
        ).substitute(theme=escaped["theme"], title=title + " · " + escaped["title"])
        prev = f'<a id="prev" href="page-{i - 1}.html">← Назад</a>' if i > 1 else ""
        following = (
            f'<a id="next" href="page-{i + 1}.html">Далее →</a>' if i < count else ""
        )
        files[f"page-{i}.html"] = with_sources((
            top
            + f'<section id="reader"><article><h1>{title}</h1><p>{escaped[f"body{i}"]}</p></article><div class="pager">{prev}<a href="index.html">Все разделы</a>{following}</div></section></main></html>'
        ), data)
    # Keep search local. The hidden articles supply the searchable copy on the index.
    files["index.html"] = render("site", data).replace(
        'href="#home"', 'href="index.html"'
    )
    for i in range(1, count + 1):
        files["index.html"] = files["index.html"].replace(
            f'href="#page-{i}"', f'href="page-{i}.html"'
        )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, source in files.items():
            archive.writestr(name, source)
        if "pattern" in data:
            archive.writestr(license_file(data["pattern"]), license_text(data["pattern"]))
            archive.writestr("template.txt", description(data["pattern"])["url"])
    return buffer.getvalue()


def apply_skeleton(source, pattern, pages):
    """Rebuild the pinned template around the local navigation and supplied content."""
    nodes = skeleton(pattern)

    def wrap(name, content, cls=""):
        tag, classes = nodes[name]
        if name == "hero" and tag != "header":
            content = "<header>" + content + "</header>"
        return f'<{tag} class="{classes} {cls}">{content}</{tag}>'

    url = description(pattern)["url"]
    notice = "<!-- " + url + "\n" + license_text(pattern) + " -->"
    source = source.replace('<html lang="ru"', f'<html lang="ru" data-pattern="{pattern}"',1)
    source = source.replace("<title>", notice+"\n<title>", 1).replace(
        "</style>", (TEMPLATES / "library.css").read_text() + "\n</style>",1)
    source = re.sub("<nav>(.*?)</nav>",lambda m:wrap("nav",m[1]),source,count=1,flags=re.S)
    def hero(m):
        body=m[1].strip()
        if pages:
            body='<div class="copy">'+body.replace("</p>", "</p></div>",1)
        else:
            body=body.replace("<div>",'<div class="copy">',1)
        return wrap("hero",body,"heroFrame")
    source = re.sub("<header>(.*?)</header>",hero,source,count=1,flags=re.S)
    if pages:
        source=source.replace("$links",wrap("grid","$links"),1)
    else:
        source=re.sub(r"<details open>.*</details>",lambda m:wrap("grid",m[0]),source,count=1,flags=re.S)
    if not pages:
        source=re.sub(r'<details(?: open)?>.*?</details>',
                      lambda m:wrap("card",m[0],"unit"),source,flags=re.S)
    credit=description(pattern)["license"]
    foot=wrap("footer",f'<a href="{url}" rel="noreferrer" target="_blank">{credit}</a>'
              + ('' if pages else '<a href="#top">Наверх ↑</a>'))
    if pages:
        return source.replace("</main>",foot+"</main>",1)
    return re.sub(r"<footer>.*?</footer>",lambda _:foot,source,count=1,flags=re.S)


def annual_chart(years):
    """A view of the numeric series frozen for this project, never remote markup."""
    low,high=min(v for _,v in years),max(v for _,v in years)
    span=years[0][0]-years[-1][0]
    points,labels,markers=[],[],[]
    for year,value in reversed(years):
        x=52+(year-years[-1][0])*242/span
        y=89-(value-low)*76/max(1,high-low)
        points.append(f"{x:.2f},{y:.2f}")
        on=" checked" if year==years[0][0] else ""
        count=f"{value:,}".replace(",","\u202f")
        labels.append(f'<label><input id="year{year}" type="radio" name="worldYear" aria-label="{year} год · {count} человек"{on}>'
                      f'<span class="year">{year}</span><span class="reading"><strong>{count}</strong><small>чел. в {year} г.</small></span></label>')
        markers.append(f'.yearSeries:has(#year{year}:checked) .graph'+'{'+f'--x:{x/3:.3f}%;--y:{y/1.08:.3f}%'+'}')
    scale=""
    for v,y in ((high,13),((low+high)/2,51),(low,89)):
        text=f"{v/1_000_000_000:.2f}".replace(".",",")
        scale+=(f'<path d="M52 {y}h242" stroke="currentColor" opacity=".27" stroke-dasharray="3,3"/>'
                f'<text x="0" y="{y+4}" font-size="12" fill="currentColor">{text}</text>')
    figure=('<figure class="yearSeries"><figcaption>Население мира · млрд человек</figcaption><div class="plot">'
            '<div class="graph"><svg viewBox="0 0 300 108" aria-hidden="true">'+scale+
            '<polyline points="'+" ".join(points)+'" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/></svg></div>'
            '<div class="years" role="radiogroup" aria-label="Население по годам">'+"".join(labels)+'</div></div></figure>')
    return figure,(TEMPLATES/"series.css").read_text()+"\n"+"\n".join(markers)


def with_sources(source, data):
    if data["theme"]=="терракот":
        rules = ("[data-theme=терракот]{--paper:#903b27;--ink:#fff5e3;--accent:#ffe0ac;"
                 "--sun:#efb356;--sea:#692210;--haze:#d9835c;--sky:#f9ddc0}"
                 "[data-theme=терракот] article,[data-theme=терракот] details{"
                 "--paper:#fff1dd;--ink:#4a2018;--accent:#863927;--sea:#923925;"
                 "color:var(--ink);background:var(--paper);padding:clamp(16px,4vw,48px);border-radius:16px}")
        source = source.replace("</style>", rules+"</style>",1)
    if not data.get("references"):
        return source
    content=[]
    for info,line in unpack(data["references"]):
        if info["key"]=="wb" and "<header" in source:
            years=json.loads(data["references"])["wb"]["series"]
            if len(years)>=2:
                plot,css=annual_chart(years)
                source=re.sub(r"(<header\b[^>]*>.*?)<svg\b.*?</svg>",lambda m:m[1]+plot,source,count=1,flags=re.S)
                source=source.replace("</style>",css+"\n</style>",1)
        url=html.escape(info['url'],quote=True)
        title=html.escape(info['title'])
        credit=(' · <a target="_blank" rel="noreferrer" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>'
                if info['key']=="wb" else "")
        content.append(f'<p>{html.escape(line)} <a href="{url}" rel="noreferrer" target="_blank">{title} ↗</a>{credit}</p>')
    box='<aside aria-label="Источники" style="border-top:1px solid currentColor;padding:20px 0;font:14px/1.6 system-ui"><b>Данные для этой версии</b>'+"".join(content)+'</aside>'
    return source.replace('</main>',box+'</main>',1)


def render(kind, data):
    validate(kind, data)
    escaped = {k: html.escape(v) for k, v in data.items()}
    if kind == "pairs":
        return Template((TEMPLATES / "pairs.html").read_text()).substitute(escaped)
    if kind == "site":
        if data.get("layout") == "страницы":
            links = []
            articles = []
            for i in range(1, section_count(data) + 1):
                name = escaped[f"heading{i}"]
                links.append(
                    f'<a class="entry" href="#page-{i}"><small>{i:02}</small><span>{name}</span><b aria-hidden="true">↗</b></a>'
                )
                articles.append(
                    f'<article hidden id="page-{i}"><h2 tabindex="-1">{name}</h2><p>{escaped[f"body{i}"]}</p></article>'
                )
            search_box = (
                '<div id="find"><input type="search" id="sectionQuery" placeholder="Поиск по разделам" aria-label="Поиск по разделам"><button id="clearQuery">Сбросить</button></div><output id="matches" aria-live="polite"></output>'
                if data.get("search") == "да"
                else ""
            )
            source = (TEMPLATES / "reader.html").read_text()
            nav = "".join(links)
            if "pattern" in data:
                source = apply_skeleton(source, data["pattern"], True)
                tag, classes = skeleton(data["pattern"])["card"]
                nav = "".join(f'<{tag} class="{classes} unit">{link}</{tag}>' for link in links)
            return with_sources(Template(source).substitute(
                escaped,
                links=nav,
                articles="".join(articles),
                searchBox=search_box,
            ), data)
        layout = (TEMPLATES / "landing.html").read_text()
        start = layout.index("<details open>")
        end = layout.rindex("</details>") + len("</details>")
        sections = "\n".join(
            f"<details{' open' if i == 1 else ''}><summary><small>{i:02}</small><span>$heading{i}</span></summary><p>$body{i}</p></details>"
            for i in range(1, section_count(data) + 1)
        )
        source = layout[:start] + sections + layout[end:]
        if "pattern" in data:
            source = apply_skeleton(source, data["pattern"], False)
        page = Template(source).substitute(escaped)
        if data.get("search") == "да":
            page = page.replace(
                '<section id="sections"><h2>Содержание</h2><div>',
                '<section id="sections"><h2>Содержание</h2><div>'
                + (TEMPLATES / "section_search.html").read_text(),
                1,
            )
        return with_sources(page,data)
    text = (TEMPLATES / "reef.html").read_text()
    theme = data["theme"]
    if theme == "ночь":
        text = text.replace("night=false", "night=true").replace(
            "☾　Ночь</button>", "☀　День</button>"
        )
    elif theme in ("лес", "песок"):
        text = text.replace("#168f9b", THEMES[theme][0]).replace(
            "#acfff7da", THEMES[theme][1] + "da"
        )
    text = text.replace("length:14", "length:" + data["count"])
    return re.sub(
        "Тихий риф|Коснитесь воды, чтобы подозвать рыбок",
        lambda m: escaped["title" if m[0] == "Тихий риф" else "detail"],
        text,
    )


def digest(source):
    return hashlib.sha256(source.encode()).hexdigest()


def verify_base(folder, old):
    file = folder / (old["id"] + ".html")
    if (
        file.name != old.get("artifact")
        or file.is_symlink()
        or not file.is_file()
        or hashlib.sha256(file.read_bytes()).hexdigest() != old.get("source_hash")
    ):
        raise ValueError(
            "Исходный файл изменён или отсутствует. Сохраните изменения отдельно."
        )
    if digest(render(old["kind"], old["project"])) != old["source_hash"]:
        raise ValueError("Версия шаблона изменилась. Автоматическая правка отключена.")


def explicit(task, kind):
    changes = {}
    if kind == "site":
        request = re.sub(r'[«"][^»"\n]+[»"]', "", task)
        request = re.sub(
            r"(?im)^[ \t]*поиск[ \t]*:[ \t]*(да|нет)\b",
            lambda m: "добавь поиск" if m[1].casefold() == "да" else "убери поиск",
            request,
        )
        layouts = re.findall(
            r"(?i)\b(отдельн\w+ (?:страниц\w*|экран\w*)|постраничн\w+ навигаци\w*|раскрывающ\w+ спис\w*)",
            request,
        )
        if layouts:
            changes["layout"] = (
                "список" if layouts[-1].casefold().startswith("раскры") else "страницы"
            )
        matches = re.findall(
            r"(?i)\b(без|убери|удали|отключи|не добавляй|с|со|добавь|нужен|включи|реализуй|сделай|встрой|добавить)\s+(?:(?:строк\w*|поле|функци\w*|локальн\w*)\s+)?поиск(?:а|ом)?\b",
            request,
        )
        if matches:
            changes["search"] = (
                "нет"
                if matches[-1].lower()
                in {"без", "убери", "удали", "отключи", "не добавляй"}
                else "да"
            )
    if kind == "pairs":
        counts = re.findall(r"(?i)\b(\d+)\s*(пар(?:ы|у|а|ами)?|карточ\w*)\b", task)
        if counts:
            amount, unit = counts[-1]
            changes["pairs"] = (
                amount
                if unit.startswith("пар")
                else str(int(amount) // 2)
                if int(amount) % 2 == 0
                else "?"
            )
    if kind == "reef":
        found = re.findall(r"(?i)\b(\d+)\s+рыб", task)
        if found:
            changes["count"] = found[-1]
    matches = re.findall(
        r'(?i)(?:назови(?:\s+сайт)?|переименуй(?:\s+сайт)? в|заголовок(?: сайта)?(?: на)?|название(?: сайта)?(?: на)?)\s*:?\s*[«"]([^»"\n]+)[»"]',
        task,
    )
    if matches:
        changes["title"] = matches[-1]
    bare = re.sub(r'[«"][^»"\n]+[»"]', "", task)
    themes = re.findall(
        r"(?i)\b(ночн\w*|ночь|т[её]мн\w*|темнее|дневн\w*|лагун\w*|лесн\w*(?=\s+(?:тем|палитр|цвет))|песочн\w*)\b",
        bare,
    )
    if themes:
        last = themes[-1].lower()
        changes["theme"] = (
            "ночь"
            if last.startswith(("ноч", "т"))
            else "лес"
            if last.startswith("лес")
            else "песок"
            if last.startswith("пес")
            else "лагуна"
        )
    if kind=="site" and re.search(r"(?i)\bтерракот\w*", bare):
        changes["theme"]="терракот"
    return changes
