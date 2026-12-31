"""Generate editable, offline PowerPoint slides from one author's lesson."""

import io
import re
import zipfile
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Pt

INK = "153F36"
PAPER = "FBF8EE"
GOLD = "FFBF58"
MINT = "B9ECD5"
DARK = "103C37"


@lru_cache(maxsize=64)
def font(size, bold):
    file = Path("/System/Library/Fonts/Supplemental") / (
        "Arial Bold.ttf" if bold else "Arial.ttf"
    )
    return ImageFont.truetype(str(file) if file.exists() else "DejaVuSans.ttf", size)


def wrap(text, size, width, bold=False):
    face = font(size, bold)
    lines = []
    line = ""
    for token in re.findall(r"\S+\s*|\s+", text):
        if line and face.getlength(line + token) > width:
            lines.append(line.rstrip())
            line = ""
        if face.getlength(token) > width:
            for char in token:
                if line and face.getlength(line + char) > width:
                    lines.append(line)
                    line = ""
                line += char
        else:
            line += token
    if line.strip():
        lines.append(line.rstrip())
    return lines


def fit(value, width, height, sizes, bold=False):
    for size in sizes:
        if len(wrap(value, size, width, bold)) * size * 1.3 <= height:
            return size
    return None


def box(slide, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE):
    item = slide.shapes.add_shape(shape, Pt(x), Pt(y), Pt(w), Pt(h))
    item.line.fill.background()
    item.fill.solid()
    item.fill.fore_color.rgb = RGBColor.from_string(fill)


def label(slide, value, x, y, width, height, size, color, bold=False):
    frame = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(width), Pt(height)).text_frame
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.TOP
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    p = frame.paragraphs[0]
    p.text = value
    p.line_spacing = Pt(size * 1.27)
    p.space_before = p.space_after = Pt(0)
    p.font.name = "Arial"
    p.font.size = Pt(size)
    p.font.bold = bold
    p.font.color.rgb = RGBColor.from_string(color)


def lesson_pptx(row, *, student=False):
    grade, subject, title, _, goal, explain, example, question = row[:8]
    deck = Presentation()
    deck.slide_width = Pt(960)
    deck.slide_height = Pt(540)
    deck.core_properties.title = title[:250]
    deck.core_properties.author = "Lumio"
    deck.core_properties.subject = subject[:250]
    meta = f"{grade} класс   /   {subject}"
    if not fit(meta, 760, 28, [17], True):
        meta = f"{grade} класс"
        title = subject + " · " + title
    headings = [title, "Разберём тему", "Пример", "Попробуй сам"]
    contents = [goal, explain, example, question]
    if not student:
        headings.append("Проверяем вместе")
        contents.append("Ответ — " + row[8] + "\n" + row[9])
    for i, (heading, body) in enumerate(zip(headings, contents, strict=True)):
        heading_size = fit(heading, 815, 124, [48, 41, 34, 27, 22], True)
        if not heading_size:
            body = heading + "\n" + body
            heading = "Тема урока"
            heading_size = 44
        size = next(
            (
                s
                for s in [35, 31, 27, 23, 20, 18]
                if sum(len(wrap(p, s, 804)) for p in body.splitlines()) * 1.3 * s < 212
            ),
            18,
        )
        lines = [line for p in body.splitlines() for line in wrap(p, size, 804)]
        capacity = int(212 / (1.3 * size))
        for start in range(0, len(lines), capacity):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            bg, fg, accent = [
                (DARK, PAPER, GOLD),
                (PAPER, INK, MINT),
                (MINT, INK, DARK),
                (GOLD, INK, PAPER),
                (DARK, PAPER, MINT),
            ][i]
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = RGBColor.from_string(bg)
            label(slide, meta, 52, 34, 780, 36, 17, fg, True)
            box(slide, 52, 80, 856, 1, fg)
            box(slide, 850, 22, 54, 46, accent, MSO_SHAPE.OVAL)
            label(
                slide,
                f"{i + 1:02}",
                865,
                31,
                40,
                32,
                19,
                PAPER if accent == DARK else INK,
                True,
            )
            label(slide, heading, 52, 104, 853, 134, heading_size, fg, True)
            label(
                slide,
                "\n".join(lines[start : start + capacity]),
                54,
                247,
                850,
                225,
                size,
                fg,
            )
            for k in range(len(headings)):
                box(slide, 52 + k * 36, 495, 28, 6 if k == i else 2, fg)
            if len(lines) > capacity:
                label(
                    slide,
                    f"{1 + start // capacity} / {(len(lines) + capacity - 1) // capacity}",
                    818,
                    478,
                    95,
                    37,
                    16,
                    fg,
                )
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def lesson_bundle(rows, *, student):
    """Fixed archive paths keep author-provided titles out of filenames."""
    audience = "Student" if student else "Teacher"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for index, row in enumerate(rows, 1):
            archive.writestr(
                f"{audience}-{index:02}.pptx", lesson_pptx(row, student=student)
            )
    return output.getvalue()
