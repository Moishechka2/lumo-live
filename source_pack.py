"""Bundle a reviewed source directory with local teaching assets. No model code runs here."""

from pathlib import Path
from html import escape
import base64
import argparse
import hashlib
import re
import json
from lxml import html
from web_workspace import source_files, course_data, MODES


def encode(d):
    return base64.b64encode(d).decode("ascii")


def variant(directory):
    src = directory / "sources"
    sources = source_files()
    rows = course_data(sources)
    return render_course(sources, rows, lambda name: (src / name).read_text())


def render_course(sources, rows, read, settings=None):
    resources = {
        x["id"]: [
            encode(sources["decks/" + x["id"] + ".pptx"]),
            sources["materials/" + x["id"] + ".html"].decode(),
            [encode(sources[f]) for f in x["audio"]],
        ]
        for x in rows
    }
    keys = [
        "main.html",
        "shell.css",
        "cards.css",
        "lesson.css",
        "catalog.js",
        "lesson.js",
        "slides.js",
        "practice.js",
    ]
    raw = {name: read(name) for name in keys}
    shell = raw["main.html"]
    title = "Урок рядом"
    if settings:
        title = escape(settings["brand"])
        labels = {
            "Урок рядом": title,
            "Библиотека уроков": escape(settings["headline"]),
            "Презентации, планы уроков и тренировки для учителя начальной школы.": escape(
                settings["caption"]
            ),
            '<p class="note">': '<button id="pickLesson" type="button">'
            + escape(settings["label"])
            + ' →</button><p class="note">',
        }
        shell = re.sub("|".join(map(re.escape, labels)), lambda m: labels[m[0]], shell)
    root = html.fragment_fromstring(shell, create_parent="div")
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if (
            el.tag
            not in "main div header section button label input select option h1 h2 h3 h4 p article nav footer dialog span small strong b em i ul li br search aside svg g path rect circle line polyline polygon ellipse".split()
        ):
            raise ValueError("Разметка требует проверки · " + el.tag)
        for key in el.attrib:
            if (
                ":" in key
                or re.search(r"(?i)url\s*\(|\\\\|javascript:", el.attrib[key])
                or key.lower().startswith("on")
                or key.lower()
                in (
                    "href",
                    "src",
                    "style",
                    "action",
                )
            ):
                raise ValueError("Проверить атрибут " + key)
    for k in [
        "favorites",
        "grade",
        "subject",
        "search",
        "reset",
        "count",
        "items",
        "lesson",
    ]:
        if len(root.xpath("//*[@id=$id]", id=k)) != 1:
            raise ValueError("Проверить элемент " + k)
    styles = "\n".join(raw[n] for n in keys if n.endswith(".css"))
    if settings:
        color, tint = MODES[settings["color"]]
        styles += """
.intro h1,.masthead .brand{overflow-wrap:anywhere}
.masthead .brand{min-width:0;white-space:normal}
#pickLesson{color:var(--ink);font-weight:bold;padding:7px 0}
#pickLesson:hover{text-decoration:underline}
.intro .note{margin-top:0}
"""
        styles += f"#pickLesson,.lessonCard .open{{color:{color}}} .filters{{background:{tint}}}"
        if settings["width"] == "компактная":
            styles += ".lessonCard{min-height:0;padding:16px}.lessonCard h2{font-size:21px}#items{gap:12px}"
    if re.search(r"(?i)@import|url\s*\(|</style|expression\(", styles):
        raise ValueError("Проверить стили")
    modules = ";\n".join(raw[n] for n in keys if n.endswith(".js"))
    if re.search(
        r"(?i)</script|\.innerHTML|new Function\b|\beval\b|document\.(location|write|cookie)|\bfetch\b|XMLHttpRequest|navigator\.|\bopen\s*\(",
        modules,
    ):
        raise ValueError("Проверить код")
    runtime = """'use strict';
const byId=id=>document.getElementById(id);
function el(tag,cls='',text){
 const node=document.createElement(tag);
 if(cls)node.className=cls;
 if(text!=null)node.textContent=String(text);
 return node;
}
function listen(button,fn){button.addEventListener('click',fn)}
const urls=new Map();
function material(row,kind,n=0){
 const k=[row.id,kind,n].join('/');
 if(!urls.has(k)){
  const src=ASSETS[row.id][kind];
  const data=kind===1?src:Uint8Array.from(atob(kind===0?src:src[n]),c=>c.charCodeAt(0));
  const type=['application/vnd.openxmlformats-officedocument.presentationml.presentation','text/html;charset=utf-8','audio/mpeg'][kind];
  urls.set(k,URL.createObjectURL(new Blob([data],{type})));
 }
 return urls.get(k);
}
const deckURL=lesson=>material(lesson,0);
const planURL=lesson=>material(lesson,1);
const audioURL=(lesson,n)=>material(lesson,2,n);
"""

    def js(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace(
            "<", r"\u003c"
        )

    script = (
        runtime
        + "\nconst LESSONS="
        + js(rows)
        + ";\nconst ASSETS="
        + js(resources)
        + ";\n"
        + modules
        + ";\ninitCatalog();"
    )
    if settings:
        script += (
            "\nconst options="
            + js(settings)
            + """;
byId('pickLesson').addEventListener('click',()=>{
 const cards=Array.from(document.querySelectorAll('.lessonCard'));
 const pick=cards.find(x=>x.dataset.id===options.pick)||cards[0];
 if(pick)pick.querySelector('.open').click();
 else byId('search').focus();
});
if(options.grade!=='все'){
 byId('grade').value=String(options.grade);byId('grade').dispatchEvent(new Event('change'));
}
"""
        )
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    digest = encode(hashlib.sha256(script.encode()).digest())
    policy = f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; img-src data:; media-src blob:; form-action 'none'; base-uri 'none'"
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>{styles}</style></head><body>{shell}<script>{script}</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    opt = parser.parse_args()
    text = variant(opt.directory)
    (opt.directory / "candidate.html").write_text(text)
    print(f"{len(text.encode())} байт")
