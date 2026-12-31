"""Original, locally drawn title sequences for Lumo's video editor."""

import asyncio
import math
import random
import tempfile
from contextlib import suppress
from math import sin
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

FF = Path.home() / ".local/bin/ffmpeg"
FPS = 24
# Typeface, collection index, ink, sky (top to horizon), moving light, relief.
_STYLES = {
    "paper": (
        "Baskerville.ttc",
        4,
        "#172940",
        ("#dfebee", "#fffbed", "#fffbed", "#eadfd1"),
        "#ffffff",
        ("#ebd1a2", "#fcf2d9", "#8ba6b7", "#496e87", "#1a3856"),
    ),
    "ocean": (
        "Avenir Next.ttc",
        2,
        "#f3fcff",
        ("#031929", "#063046", "#07435d", "#43b5bc"),
        "#81fbe7",
        ("#47c4c0", "#11999d", "#02657a", "#044358", "#062239"),
    ),
    "forest": (
        "Baskerville.ttc",
        4,
        "#fffbe5",
        ("#0c282d", "#11382e", "#215345", "#adb370"),
        "#ffe696",
        ("#6d9166", "#417661", "#215749", "#113b36", "#0a2226"),
    ),
    "dusk": (
        "Georgia.ttf",
        0,
        "#fff5e7",
        ("#100e36", "#332052", "#5a325d", "#ff9466"),
        "#ff925c",
        ("#d36465", "#9d4964", "#603661", "#382450", "#1b183c"),
    ),
    "studio": (
        "HelveticaNeue.ttc",
        1,
        "#f5f7ff",
        ("#221452", "#0c1330", "#0c1027", "#321861"),
        "#5440e1",
        ("#6c34e2", "#499fff", "#725afd", "#ae67ff", "#4827bb"),
    ),
}


def _layout(text, font, width):
    """Balance lines by measured width, disfavor orphaned prepositions."""
    words = text.split()
    lengths = [font.getlength(word) for word in words]
    if max(lengths) > width:
        return None
    space = font.getlength(" ")
    best = {len(words): (0, [])}
    for i in reversed(range(len(words))):
        line = -space
        for j in range(i, len(words)):
            line += lengths[j] + space
            if line > width:
                break
            cost, rest = best[j + 1]
            cost += 1 + (1 - line / width) ** 2
            if j < len(words) - 1 and len(words[j]) <= 2:
                cost += 1.4
            if words[j].endswith((".", "!", "?", "…")):
                cost -= 0.35
            if i not in best or cost < best[i][0]:
                best[i] = cost, [" ".join(words[i : j + 1]), *rest]
    return best[0][1]


def _title(size, text, style):
    """Rasterize once per scene. Include overhangs, descenders and accents."""
    w, h = size
    width, height = int(w * 0.82), int(h * 0.42)
    name, index = _STYLES[style][:2]
    # A word that cannot fit even at the minimum size gets broken across lines.
    minimum = 34
    small = ImageFont.truetype(name, minimum, index=index)
    words = []
    for word in text.split():
        while small.getlength(word) > width:
            n = len(word) - 1
            while small.getlength(word[:n]) > width:
                n -= 1
            words.append(word[:n])
            word = word[n:]
        words.append(word)
    text = " ".join(words)

    def measure(px):
        font = ImageFont.truetype(name, px, index=index)
        lines = _layout(text, font, width)
        if not lines:
            return None
        bounds = [font.getbbox(line, anchor="ls") for line in lines]
        step = round(px * 1.14)
        top = min(i * step + b[1] for i, b in enumerate(bounds))
        bottom = max(i * step + b[3] for i, b in enumerate(bounds))
        span = max(b[2] - b[0] for b in bounds)
        if span <= width and bottom - top <= height:
            return font, lines, bounds, step, top, bottom, span
        return None

    low, high = 18, 114 if w > h else 106
    result = None
    while low <= high:
        px = (low + high) // 2
        if fit := measure(px):
            result = fit
            low = px + 1
        else:
            high = px - 1
    if not result:
        raise ValueError("Текст не помещается в кадр.")

    def stranded(rows):
        return any(len(line.split()[-1]) <= 2 for line in rows[:-1])

    # Try a slightly smaller setting to keep a preposition with its noun.
    if stranded(result[1]):
        largest = result[0].size
        for smaller in range(largest - 1, round(largest * 0.90) - 1, -1):
            fit = measure(smaller)
            if fit and len(fit[1]) <= len(result[1]) and not stranded(fit[1]):
                result = fit
                break
    font, lines, bounds, step, top, bottom, span = result
    mask = Image.new("L", (span + 4, bottom - top + 4))
    pen = ImageDraw.Draw(mask)
    for i, (line, box) in enumerate(zip(lines, bounds)):
        x = (mask.width - box[0] - box[2]) // 2
        pen.text((x, 2 + i * step - top), line, font=font, anchor="ls", fill=255)
    return mask


def _mix(a, b, amount):
    return tuple(round(x + amount * (y - x)) for x, y in zip(a, b))


def _wash(size, colors):
    stops = [ImageColor.getrgb(c) for c in colors]
    strip = Image.new("RGB", (1, len(stops)))
    strip.putdata(stops)
    return strip.resize(size, Image.Resampling.BILINEAR)


def _relief(size, style, layer, rng):
    """Supersample a single moving plane, retaining only its visible strip."""
    w, h = size
    width, depth = round(w * 1.36), round(h * 0.36)
    colors = _STYLES[style][-1]
    color = ImageColor.getrgb(colors[layer])
    art = Image.new("RGBA", (width * 2, depth * 2))
    pen = ImageDraw.Draw(art)
    phase = layer * 1.97
    waves = style in ("studio", "paper")

    def edge(x):
        u = x / (2 * w)
        if waves:
            ripple = 0.045 * sin(6 * u + phase) + 0.038 * sin(3.2 * u - phase)
        elif style == "ocean":
            ripple = 0.009 * sin(9 * u + phase) + 0.006 * sin(17 * u + layer)
        else:
            ripple = 0.027 * sin(6 * u + phase) + 0.014 * sin(16 * u + layer)
            ripple += 0.004 * sin(42 * u - phase) + 0.002 * sin(87 * u)
        return round(2 * h * (0.146 + 0.037 * layer + ripple))

    far = width * 2
    path = [(x, edge(x)) for x in range(0, far + 5, 5)]
    if waves:
        # Shade perpendicular to the edge, so curved ridges carry a fine
        # highlight and cast a soft shadow even when the planes cross.
        roll = Image.new("RGBA", (1, 2 * depth))
        shades = []
        for y in range(2 * depth):
            v = y / (2 * h)
            if style == "studio":
                tint = 0.91 * (1 - math.exp(-v * 34))
                tint += 0.08 * sin(y * 0.70) ** 2
                tone = _mix(color, (11, 12, 39), tint)
            else:
                tone = _mix(color, (255, 255, 255), 0.28 * math.exp(-v * 27))
                tone = _mix(tone, (8, 24, 45), 0.18 * (1 - math.exp(-v * 11)))
            shades.append((*tone, 255))
        roll.putdata(shades)
        for x in range(far):
            art.paste(roll, (x, edge(x)))
        pen.line(path, fill=_mix(color, (255, 255, 255), 0.64), width=3)
    else:
        pen.polygon([*path, (far, 2 * depth), (0, 2 * depth)], fill=color)
    if style == "forest":
        for x in range(0, far, 6 + layer * 3):
            y = edge(x) + 9
            length = rng.uniform(0.3, 1) * h * (0.075 + 0.027 * layer)
            shade = _mix(color, (10, 27, 24), rng.random() * 0.24)
            for i in range(6):
                bottom = y - length * (0.66 - i * 0.137)
                radius = length * (0.055 + i * 0.021)
                pen.polygon(
                    [
                        (x, bottom - 0.35 * length),
                        (x - radius, bottom),
                        (x, bottom - 0.03 * length),
                        (x + radius, bottom),
                    ],
                    shade,
                )
    if style == "ocean":
        pen.line(path, fill=_mix(color, (155, 255, 242), 0.6), width=3)
        for _ in range(200):
            x = rng.randrange(far)
            y = edge(x) + rng.randrange(4, round(0.10 * h))
            pen.line(
                (x, y, x + rng.randrange(5, 70), y),
                fill=_mix(color, (194, 255, 238), rng.random() * 0.22),
                width=2,
            )
    cropped = art.getbbox()[1] // 2
    return art.resize((width, depth), Image.Resampling.LANCZOS).crop(
        (0, max(0, cropped - 3), width, depth)
    )


class _Backdrop:
    def __init__(self, size, style):
        self.size, self.style = size, style
        w, h = size
        _, _, self.ink, sky, light, _ = _STYLES[style]
        self.sky = _wash((w, round(h * 0.89)), (*sky[:3], sky[2], sky[-1]))
        self.light = light
        disk = round(min(w, h) * 0.122)
        sun = Image.new("L", (disk * 4, disk * 4))
        ImageDraw.Draw(sun).ellipse((0, 0, disk * 4 - 1, disk * 4 - 1), fill=255)
        self.sun = sun.resize((disk, disk), Image.Resampling.LANCZOS)
        radius = round(min(w, h) * 0.32)
        self.halo = (
            Image.radial_gradient("L")
            .point(lambda v: round(185 * max(0, 1 - v / 180) ** 2))
            .resize((2 * radius, 2 * radius))
        )
        rng = random.Random(19)
        self.planes = [_relief(size, style, i, rng) for i in range(5)]
        if style in ("studio", "paper"):
            self.upper = [
                plane.transpose(Image.Transpose.ROTATE_180) for plane in self.planes
            ]
        self.flecks = [
            (rng.random(), rng.random(), rng.uniform(0, 6.28)) for _ in range(100)
        ]

    def frame(self, t, title, opacity):
        w, h = self.size
        canvas = Image.new("RGB", self.size)
        canvas.paste(self.sky)
        pen = ImageDraw.Draw(canvas, "RGBA")
        x = round(w * (0.68 + 0.085 * sin(t * 0.37)))
        y = round(h * (0.765 + 0.009 * sin(0.45 * t)))
        abstract = self.style in ("paper", "studio")
        high = self.style == "forest" or abstract
        if high:
            y = round(h * (0.135 + 0.024 * sin(t * 0.39)))
        r = self.halo.width // 2
        canvas.paste(self.light, (x - r, y - r, x + r, y + r), self.halo)
        if not high:
            d = self.sun.width
            left, top = x - d // 2, y - d // 2
            canvas.paste("#ffedc5", (left, top, left + d, top + d), self.sun)
        if not abstract:
            for a, b, phase in self.flecks:
                px = a * w + 9 * sin(t * 0.4 + phase)
                py = b * h * 0.23 + 6 * sin(t * 0.71 - phase)
                alpha = int((0.60 + 0.39 * sin(phase + t * 1.7)) * (1 - b) * 210)
                pen.ellipse((px, py, px + 2, py + 2), fill=(255, 244, 202, alpha))
        for i, plane in enumerate(self.planes):
            offset = round(w * (0.18 + 0.16 * sin(t * (0.22 + 0.066 * i) + 1.4 * i)))
            canvas.paste(plane, (-offset, h - plane.height), plane)
            if abstract:
                upper = self.upper[i]
                canvas.paste(
                    upper, (offset + w - plane.width, -round(0.075 * h)), upper
                )
        if self.style == "ocean":
            for a, b, phase in self.flecks:
                px = x + (a - 0.5) * (34 + b * 146)
                py = (0.81 + 0.18 * b) * h + 4 * sin(t * 1.8 + phase)
                strength = (0.5 + 0.5 * sin(t * 3 + phase)) ** 2
                pen.line(
                    (px, py, px + 24 * strength, py),
                    fill=(255, 248, 200, int(206 * strength * (1 - b))),
                    width=2,
                )
        mask = title if opacity >= 1 else title.point(lambda v: round(v * opacity))
        left = (w - mask.width) // 2
        top = round(0.475 * h - mask.height / 2)
        canvas.paste(self.ink, (left, top, left + mask.width, top + mask.height), mask)
        return canvas.tobytes()


async def render(
    file: Path,
    scenes: list[dict],
    style: str,
    update,
    *,
    horizontal=False,
    speech: Path | None = None,
) -> str:
    """Stream frames to FFmpeg without publishing a partial or cancelled file."""
    if style not in _STYLES or not 1 <= len(scenes) <= 8:
        raise ValueError("Проверьте стиль и количество сцен.")
    size = (1280, 720) if horizontal else (720, 1280)
    w, h = size
    timeline = []
    elapsed = 0.0
    for scene in scenes:
        text = scene["text"].strip()
        seconds = float(scene["duration"])
        if not 3 <= len(text) <= 95 or not 1.5 <= seconds <= 18:
            raise ValueError("Проверьте длину титра и длительность сцены.")
        elapsed += seconds
        timeline.append((text, round(elapsed * FPS)))
    total = timeline[-1][1]
    duration = total / FPS
    bg = await asyncio.to_thread(_Backdrop, size, style)
    file.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix=".motion-", dir=file.parent) as tmp:
        target = Path(tmp).resolve() / "cut.mp4"
        audio = ["-an"]
        if speech is not None:
            audio = [
                "-f",
                "wav",
                "-i",
                str(speech.resolve()),
                "-map",
                "0:v",
                "-map",
                "1:a:0",
                "-af",
                "apad",
                "-t",
                f"{duration:.8f}",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
            ]
        proc = await asyncio.create_subprocess_exec(
            str(FF),
            "-loglevel",
            "error",
            "-xerror",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-framerate",
            str(FPS),
            "-i",
            "pipe:0",
            *audio,
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(target),
            stdin=asyncio.subprocess.PIPE,
        )
        try:
            start = 0
            for n, (text, end) in enumerate(timeline):
                title = await asyncio.to_thread(_title, size, text, style)
                for frame in range(start, end):
                    fade = min(
                        1.0,
                        (frame - start + 1) / 6 if n else 1.0,
                        (end - frame) / 6 if end < total else 1.0,
                    )
                    pixels = await asyncio.to_thread(
                        bg.frame, frame / FPS, title, fade * fade * (3 - 2 * fade)
                    )
                    proc.stdin.write(pixels)
                    await proc.stdin.drain()
                    if frame == start or (frame + 1) % FPS == 0 or frame + 1 == end:
                        update(
                            f"Сцена {n + 1} из {len(scenes)} · кадр {frame + 1} / {total}"
                        )
                start = end
            proc.stdin.close()
            if await proc.wait() or not target.stat().st_size:
                raise ValueError("Не удалось собрать ролик MP4.")
            target.replace(file)
        finally:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
    return f"{w} × {h} · {FPS} кадра/с · {duration:.2f} с"
