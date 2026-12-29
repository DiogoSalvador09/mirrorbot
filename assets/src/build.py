"""Draw every image in assets/.

    pip install fonttools brotli uharfbuzz pillow
    python assets/src/build.py --fonts DIR

DIR holds Geist-Regular, Geist-SemiBold, GeistMono-Regular and GeistPixel-Square
as .woff2 (SIL Open Font License 1.1, github.com/vercel/geist-font and
github.com/vercel/geistpixel-font). GitHub blocks fonts inside SVG files, so all
text is written as outlines and no font file is needed to view the results.

PNG files are screenshots of the SVGs taken with headless Edge or Chrome
(--browser PATH). Without a browser only the SVGs are written.

One rule runs through all of it: dots are the group, solid shapes are the bot.
"""

from __future__ import annotations

import argparse
import base64
import io
import subprocess
import tempfile
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image

OUT = Path(__file__).resolve().parent.parent
NAME = "Mirrorbot"
TAGLINE = "The Discord bot that learns your group and becomes one of you."
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

LIGHT = {
    "ink": "#0a0a0a",
    "bg": "#ffffff",
    "muted": "#5f5f5f",
    "line": "#d4d4d4",
    "tint": "#f1f1f1",
}
DARK = {"ink": "#f5f5f5", "bg": "#0a0a0a", "muted": "#a0a0a0", "line": "#333333", "tint": "#1c1c1c"}


def n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Face:
    """A font that can shape a line of text and return it as an SVG path."""

    def __init__(self, path: Path):
        self.font = TTFont(path)
        self.font.flavor = None
        raw = io.BytesIO()
        self.font.save(raw)
        self.hb = hb.Font(hb.Face(raw.getvalue()))
        self.glyphs = self.font.getGlyphSet()
        self.order = self.font.getGlyphOrder()

    def shape(self, text: str) -> list[tuple[str, float, float]]:
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf)
        x, out = 0, []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            out.append((self.order[info.codepoint], x + pos.x_offset, pos.x_advance))
            x += pos.x_advance
        return out

    def width(self, text: str, size: float) -> float:
        return sum(adv for _, _, adv in self.shape(text)) * size / 1000

    def path(self, text: str, x: float, y: float, size: float) -> str:
        k = size / 1000
        pen = SVGPathPen(self.glyphs, ntos=n)
        for glyph, gx, _ in self.shape(text):
            self.glyphs[glyph].draw(TransformPen(pen, (k, 0, 0, -k, x + gx * k, y)))
        return pen.getCommands()

    def wrap(self, text: str, size: float, width: float) -> list[str]:
        lines = [""]
        for word in text.split():
            trial = f"{lines[-1]} {word}".strip()
            if lines[-1] and self.width(trial, size) > width:
                lines.append(word)
            else:
                lines[-1] = trial
        return lines


# --- pixel lettering -------------------------------------------------------

PX = 38  # Geist Pixel Square draws on a 38 unit grid
CAP = 19  # capital height in those pixels


def pixels(face: Face, text: str) -> set[tuple[int, int]]:
    """Read the lettering back as grid cells (column, row above the baseline)."""
    cells = set()
    shift = 0
    for glyph, gx, adv in face.shape(text):
        gx -= shift
        if glyph == "space":
            shift += 5 * PX  # the font's word space is too loose at display size
            continue
        pen = DecomposingRecordingPen(face.glyphs)
        face.glyphs[glyph].draw(pen)
        edges, first, last = [], None, None
        for op, args in pen.value:
            if op == "moveTo":
                first = last = args[0]
            elif op == "lineTo":
                edges.append((last, args[0]))
                last = args[0]
            elif op == "closePath":
                edges.append((last, first))
        for col in range(int(adv // PX) + 1):
            for row in range(CAP + 1):
                cx, cy = (col + 0.5) * PX, (row + 0.5) * PX
                winding = 0
                for (x0, y0), (x1, y1) in edges:
                    if x0 == x1 and x0 > cx and min(y0, y1) < cy < max(y0, y1):
                        winding += 1 if y1 > y0 else -1
                if winding:
                    cells.add((round(gx / PX) + col, row))
    return cells


def mirrored(
    lines: list[str],
    face: Face,
    x: float,
    top: float,
    p: float,
    ink: str,
    leading: int = 25,
    depth: int = CAP,
) -> tuple[str, float, float]:
    """Solid pixel lettering with a halftone reflection under its last baseline.

    Returns the drawing, its right edge and the y of the mirror line."""
    solid, base = "", top + p * (CAP + leading * (len(lines) - 1))
    dots: dict[int, list[float]] = {}
    right = 0.0
    for i, line in enumerate(lines):
        up = leading * (len(lines) - 1 - i)
        runs: dict[int, list[int]] = {}
        for col, row in pixels(face, line):
            runs.setdefault(row, []).append(col)
            if row + up < depth:
                dots.setdefault(row + up, []).append(x + (col + 0.5) * p)
            right = max(right, x + (col + 1) * p)
        # Rows are merged into bars so no hairline shows between pixels.
        for row, cols in runs.items():
            cols.sort()
            start = prev = cols[0]
            for col in cols[1:] + [10**6]:
                if col != prev + 1:
                    y = base - (row + up + 1) * p
                    solid += f"M{n(x + start * p)} {n(y)}h{n((prev - start + 1) * p)}v{n(p + 0.15)}H{n(x + start * p)}z"
                    start = col
                prev = col
    out = f'<path fill="{ink}" d="{solid}"/><g stroke="{ink}" stroke-linecap="round">'
    gap = 3 * p
    for row, xs in sorted(dots.items()):
        size = p * (0.92 - 0.7 * row / depth)
        y = base + gap + (row + 0.5) * p
        out += (
            f'<path stroke-width="{n(size)}" d="'
            + "".join(f"M{n(v)} {n(y)}h0" for v in sorted(xs))
            + '"/>'
        )
    return out + "</g>", right, base


def svg(w: float, h: float, body: str, label: str, style: str = "") -> str:
    css = f"<style>{style}</style>" if style else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{n(w)}" height="{n(h)}" '
        f'viewBox="0 0 {n(w)} {n(h)}" role="img" aria-label="{label}"><title>{label}</title>'
        f"{css}{body}</svg>\n"
    )


# --- logo ------------------------------------------------------------------


def mark(cx: float, cy: float, size: float, ink: str) -> str:
    """A speech bubble with a mirror down its middle: many dots, one voice."""
    k = size / 300
    p, body = 54, ""
    for col, r in enumerate((24.5, 21, 16.5)):
        for row in range(5):
            if col == 2 and row in (0, 4):
                continue
            body += f'<circle cx="{-33.5 - col * p}" cy="{(row - 2) * p}" r="{r}"/>'
    # The tail sits on the outside corner. Under the mirror line it would turn
    # the solid half into a letter P.
    body += '<path d="M9 -132.5H20A132.5 132.5 0 0 1 134 67.5L154 138L82 117.2A132.5 132.5 0 0 1 20 132.5H9Z"/>'
    return f'<g transform="translate({n(cx)} {n(cy)}) scale({round(k, 4)})" fill="{ink}">{body}</g>'


def logo() -> str:
    return svg(
        512,
        512,
        '<rect width="512" height="512" fill="#0a0a0a"/>' + mark(256, 256, 316, "#fff"),
        "Mirrorbot logo",
    )


# --- icons -----------------------------------------------------------------


def icons(ink: str) -> dict[str, str]:
    """40 px grid, 3 px round stroke, 3.6 px dots."""

    def dots(*pts: tuple[float, float], r: float = 1.8) -> str:
        return "".join(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="{ink}" stroke="none"/>' for x, y in pts
        )

    def fill(d: str) -> str:
        return f'<path d="{d}" fill="{ink}" stroke="none"/>'

    def line(d: str) -> str:
        return f'<path d="{d}"/>'

    return {
        # A book: the group's dots on one page, set as lines on the other.
        "learn": line(
            "M20 10.5C17 8 12 7 5.5 7V30C12 30 17 31 20 33.5C23 31 28 30 34.5 30V7C28 7 23 8 20 10.5V33"
        )
        + dots(
            (10.5, 13.5),
            (15.2, 14.5),
            (10.5, 18.7),
            (15.2, 19.7),
            (10.5, 23.9),
            (15.2, 24.9),
            r=1.5,
        )
        + line("M25.5 15.5L29.5 14.6M25.5 22.5L29.5 21.6"),
        # The logo itself. Not a head and shoulders: the bot learns the group,
        # and a lone figure would read as a user profile.
        "become": mark(19.6, 20, 34, ink).replace('fill="', 'stroke="none" fill="'),
        # A clock hand running backwards.
        "remember": line("M7.2 13.5A14 14 0 1 1 6 20")
        + line("M6.5 5.5V13.8H14.8")
        + line("M20 12.5V20.5L25.5 24"),
        # Someone else's bubble, and the bot's own beside it.
        "join-in": line("M11 24.5L5.5 29V9A3.5 3.5 0 0 1 9 5.5H25.5A3.5 3.5 0 0 1 29 9V11.5")
        + dots((11.5, 11.5), (17.2, 11.5), (22.9, 11.5))
        + fill(
            "M18.5 16H32A4 4 0 0 1 36 20V36L30.5 31.5H18.5A4 4 0 0 1 14.5 27.5V20A4 4 0 0 1 18.5 16Z"
        ),
        # Columns of dots that end in a solid one.
        "improve": dots(
            (5.5, 33), (12.8, 33), (12.8, 26.5), (20.1, 33), (20.1, 26.5), (20.1, 20), r=2.4
        )
        + fill(
            "M31 5.5L37.5 13H34V33.5A1.8 1.8 0 0 1 32.2 35.3H29.8A1.8 1.8 0 0 1 28 33.5V13H24.5Z"
        ),
        "privacy": line("M12 18V13A8 8 0 0 1 28 13V18")
        + f'<path fill-rule="evenodd" fill="{ink}" stroke="none" d="M10.5 17H29.5A3.5 3.5 0 0 1 33 20.5V32A3.5 3.5 0 0 1 29.5 35.5H10.5A3.5 3.5 0 0 1 7 32V20.5A3.5 3.5 0 0 1 10.5 17ZM20 22.2A2.7 2.7 0 0 0 18.4 27.1V30.5H21.6V27.1A2.7 2.7 0 0 0 20 22.2Z"/>',
        # The bot's bubble, inside your own computer.
        "local": line("M8 26V10A3 3 0 0 1 11 7H29A3 3 0 0 1 32 10V26")
        + line("M4.5 32H35.5")
        + fill(
            "M15.5 12H24.5A2.5 2.5 0 0 1 27 14.5V20A2.5 2.5 0 0 1 24.5 22.5H20L15.5 26.5V22.5A2.5 2.5 0 0 1 13 20V14.5A2.5 2.5 0 0 1 15.5 12Z"
        ),
        "evaluate": line("M5.5 10L9 13.5L15 6.5M5.5 21.5L9 25L15 18")
        + line("M21.5 10.5H34.5M21.5 22H34.5")
        + dots((9.5, 33.5), (21.5, 33.5), (28, 33.5), (34.5, 33.5), r=2),
    }


ICON_LABEL = {"local": "runs locally", "join-in": "join in"}


def icon_svg(name: str, ink: str) -> str:
    body = (
        f'<g fill="none" stroke="{ink}" stroke-width="3" stroke-linecap="round" '
        f'stroke-linejoin="round">{icons(ink)[name]}</g>'
    )
    return svg(40, 40, body, ICON_LABEL.get(name, name))


# --- demo ------------------------------------------------------------------

LOOP = 12.0


class Demo:
    """An invented chat. Everything is visible by default and the animation only
    hides things before their cue, so a still renderer shows the full scene."""

    W, H = 850, 524

    def __init__(self, faces: dict[str, Face], c: dict[str, str], freeze: float | None = None):
        self.f, self.c, self.freeze = faces, c, freeze
        self.css: list[str] = []
        self.keys: set[str] = set()

    def text(self, x, y, s, size=17, face="regular", color="ink") -> str:
        return f'<path fill="{self.c[color]}" d="{self.f[face].path(s, x, y, size)}"/>'

    def cue(self, start: float, body: str, end: float | None = None) -> str:
        """Show body from start until end, or until the loop fades out."""
        key = f"k{int(start * 100)}" + (f"_{int(end * 100)}" if end else "")
        if key not in self.keys:
            self.keys.add(key)
            a, b = start / LOOP * 100, (start + 0.22) / LOOP * 100
            c, d = (end / LOOP * 100, end / LOOP * 100 + 0.01) if end else (97.5, 99.5)
            rise = "" if end else "transform:translateY(7px);"
            self.css.append(
                f"@keyframes {key}{{0%,{n(a)}%{{opacity:0;{rise}}}{n(b)}%,{n(c)}%{{opacity:1;transform:none}}"
                f"{n(d)}%,100%{{opacity:0}}}}.{key}{{animation:{key} {n(LOOP)}s linear infinite}}"
            )
        hidden = ' opacity="0"' if end else ""
        return f'<g class="{key}"{hidden}>{body}</g>'

    def typing(self, x, y) -> str:
        return "".join(
            f'<circle class="t t{i}" cx="{x + 5 + i * 11}" cy="{y}" r="3.2" fill="{self.c["ink"]}"/>'
            for i in range(3)
        )

    def avatar(self, who: str, x: float, y: float) -> str:
        """People are dot patterns, Mirror is the logo, the chatbot is a blank."""
        ink, r = self.c["ink"], 18
        cx, cy = x + r, y + r
        if who == "Mirror":
            return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{ink}"/>' + mark(
                cx, cy, 21, self.c["bg"]
            )
        if who == "Chatbot":
            return f'<circle cx="{cx}" cy="{cy}" r="{r - 1}" fill="none" stroke="{ink}" stroke-width="2"/>'
        out = ""
        for i in range(-3, 4):
            for j in range(-3, 4):
                if i * i + j * j > 11:
                    continue
                size = {
                    "Theo": 2.35 - abs(i * i + j * j) ** 0.5 * 0.45,
                    "Wren": 1.55 + (i + j) * 0.26,
                    "Priya": 2.3 if j % 2 else 1.0,
                }[who]
                out += f'<circle cx="{n(cx + i * 5.2)}" cy="{n(cy + j * 5.2)}" r="{n(max(size, 0.55))}"/>'
        return f'<g fill="{ink}">{out}</g>'

    def head(self, who: str, x: float, y: float, bot: bool = False) -> str:
        out = self.avatar(who, x, y) + self.text(x + 50, y + 13, who, 16, "semibold")
        if bot:
            bx = x + 50 + self.f["semibold"].width(who, 16) + 8
            out += f'<rect x="{n(bx)}" y="{n(y)}" width="35" height="17" rx="3" fill="{self.c["ink"]}"/>'
            out += self.text(bx + 5.3, y + 12.8, "BOT", 12.5, "mono", "bg")
        return out

    def message(
        self, who: str, s: str, x: float, y: float, width: float = 400, bot: bool = False
    ) -> str:
        out = self.head(who, x, y, bot)
        for i, line in enumerate(self.f["regular"].wrap(s, 17, width)):
            out += self.text(x + 50, y + 35 + i * 24, line)
        return out

    def draw(self) -> str:
        c = self.c
        lx, rx, top = 28, 566, 94
        out = f'<rect x=".5" y=".5" width="{self.W - 1}" height="{self.H - 1}" rx="12" fill="{c["bg"]}" stroke="{c["line"]}"/>'
        out += self.text(lx, 32, "Example conversation", 14, "mono", "muted")
        out += self.text(lx - 2, 68, "With Mirrorbot", 1000 / PX, "pixel") + self.text(
            rx - 2, 68, "Plain chatbot", 1000 / PX, "pixel"
        )
        out += f'<path d="M538.5 48V{self.H - 24}" stroke="{c["line"]}"/>'

        ask = "bought a tent. 2 person, waterproof. thoughts?"
        step = 58
        rows = [top + i * step for i in range(4)]
        # The question never leaves, so the loop has no empty frame.
        out += self.message("Theo", ask, lx, rows[0])
        out += self.cue(1.0, self.message("Wren", "after last time?", lx, rows[1]))
        out += self.cue(1.9, self.message("Priya", "theo no", lx, rows[2]))

        y = rows[3]
        band = (
            f'<rect x="{lx - 12}" y="{y - 10}" width="506" height="90" rx="8" fill="{c["tint"]}"/>'
        )
        out += self.cue(2.9, band + self.head("Mirror", lx, y, bot=True))
        out += self.cue(3.0, self.typing(lx + 50, y + 30), end=4.2)
        out += self.cue(
            4.2, self.text(lx + 50, y + 35, "it's waterproof. says nothing about sheep")
        )
        chip = f'<rect x="{lx + 50}" y="{y + 47}" width="58" height="24" rx="12" fill="{c["bg"]}" stroke="{c["line"]}"/>'
        out += self.cue(
            5.9,
            chip
            + self.text(lx + 61, y + 63.5, "ha", 14, "semibold")
            + self.text(lx + 87, y + 63.5, "3", 14, "mono"),
        )
        y += 94
        out += self.cue(5.1, self.message("Wren", "THE SHEEP", lx, y))
        out += self.cue(6.2, self.message("Theo", "it was ONE sheep", lx, y + step))

        note = self.H - 24
        out += self.cue(
            7.6,
            self.text(
                lx, note, "Nobody brought up the sheep. It remembered.", 15, "regular", "muted"
            ),
        )
        out += self.cue(
            8.4, self.text(rx, note, "True of any tent, in any group.", 15, "regular", "muted")
        )

        out += self.message("Theo", ask, rx, top, 206)
        y = top + 82
        out += self.cue(1.3, self.head("Chatbot", rx, y, bot=True))
        out += self.cue(1.4, self.typing(rx + 50, y + 30), end=7.0)
        answer = (
            "Great choice! A waterproof 2-person tent is a fantastic option. Consider ventilation, "
            "pole material and setup time. Would you like me to compare some popular models?"
        )
        body = "".join(
            self.text(rx + 50, y + 35 + i * 24, line)
            for i, line in enumerate(self.f["regular"].wrap(answer, 17, 206))
        )
        out += self.cue(7.0, body)
        return out

    def render(self) -> str:
        body = self.draw()
        css = "".join(self.css)
        css += "@keyframes t{0%,60%,100%{opacity:.25}30%{opacity:1}}.t{animation:t 1s linear infinite}.t1{animation-delay:.15s}.t2{animation-delay:.3s}"
        if self.freeze is not None:
            css += f"*{{animation-play-state:paused!important;animation-delay:-{self.freeze}s!important}}"
        css += "@media(prefers-reduced-motion:reduce){*{animation:none!important}}"
        label = (
            "Example conversation. Theo: bought a tent. 2 person, waterproof. thoughts? Wren: after last time? "
            "Priya: theo no. Mirror, a bot: it&#39;s waterproof. says nothing about sheep. Wren: THE SHEEP. "
            "Theo: it was ONE sheep. A plain chatbot answers the same message with generic tent advice."
        )
        return svg(self.W, self.H, body, label, css)


# --- banner and social preview ----------------------------------------------


def banner(faces: dict[str, Face], c: dict[str, str]) -> str:
    cols = max(col for col, _ in pixels(faces["pixel"], NAME)) + 1
    left = min(col for col, _ in pixels(faces["pixel"], NAME))
    p = 900 / (cols - left)
    art, _, base = mirrored([NAME], faces["pixel"], 4 - left * p, 8, p, c["ink"])
    art += mark(1130, base - p * CAP / 2 + p * 6, 220, c["ink"])
    y = base + p * 25 + 44
    art += f'<path fill="{c["ink"]}" d="{faces["regular"].path(TAGLINE, 4, y, 38)}"/>'
    return svg(1280, y + 18, art, f"{NAME}. {TAGLINE}")


def social(faces: dict[str, Face]) -> str:
    c = DARK
    art, _, _base = mirrored(
        [NAME],
        faces["pixel"],
        72 - 2 * 7.4,
        215,
        7.4,
        c["ink"],
        leading=26,
        depth=22,
    )
    body = (
        f'<rect width="1280" height="640" fill="{c["bg"]}"/>' + art + mark(146, 112, 150, c["ink"])
    )
    body += f'<path fill="{c["ink"]}" d="{faces["regular"].path(TAGLINE, 72, 578, 38)}"/>'
    return svg(1280, 640, body, f"{NAME}. {TAGLINE}")


def shoot(
    browser: str, source: str, target: Path, w: int, h: int, scale: float = 1, clear: bool = False
) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(
            f"<style>*{{margin:0}}svg{{display:block;width:{w}px;height:{h}px}}</style>{source}",
            encoding="utf-8",
        )
        args = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-prefers-no-reduced-motion",
            "--inprivate",
            "--disable-sync",
            f"--user-data-dir={tmp}/profile",
            f"--force-device-scale-factor={scale}",
            f"--window-size={w},{h}",
            f"--screenshot={target}",
        ]
        if clear:
            args.append("--default-background-color=00000000")
        subprocess.run([*args, page.as_uri()], check=True, capture_output=True, timeout=90)


def gif(
    browser: str,
    faces: dict[str, Face],
    c: dict[str, str],
    target: Path,
    fps: int = 10,
    batch: int = 12,
) -> None:
    """Film the demo by freezing it at each frame, several frames per screenshot."""
    w, h, frames = Demo.W, Demo.H, []
    times = [i / fps for i in range(int(LOOP * fps))]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for i in range(0, len(times), batch):
            part = times[i : i + batch]
            # As images, so one frame's styles cannot reach the next.
            page = "".join(
                '<img style="display:block" src="data:image/svg+xml;base64,'
                + base64.b64encode(Demo(faces, c, freeze=t).render().encode()).decode()
                + '">'
                for t in part
            )
            sheet = Path(tmp) / f"{i}.png"
            shoot(browser, page, sheet, w, h * len(part))
            with Image.open(sheet) as image:
                grey = image.convert("L")
                frames += [
                    grey.crop((0, k * h, w, (k + 1) * h)).quantize(32) for k in range(len(part))
                ]
    frames[0].save(
        target, save_all=True, append_images=frames[1:], duration=1000 // fps, loop=0, optimize=True
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fonts", type=Path, required=True)
    parser.add_argument("--browser", default=EDGE)
    args = parser.parse_args()
    faces = {
        key: Face(args.fonts / f"{file}.woff2")
        for key, file in {
            "regular": "Geist-Regular",
            "semibold": "Geist-SemiBold",
            "mono": "GeistMono-Regular",
            "pixel": "GeistPixel-Square",
        }.items()
    }

    (OUT / "icons").mkdir(exist_ok=True)
    files = {"logo.svg": logo()}
    for theme, c in (("light", LIGHT), ("dark", DARK)):
        files[f"banner-{theme}.svg"] = banner(faces, c)
        files[f"demo-{theme}.svg"] = Demo(faces, c).render()
        for name in icons(c["ink"]):
            files[f"icons/{name}-{theme}.svg"] = icon_svg(name, c["ink"])
    for name, text in files.items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")

    if Path(args.browser).exists():
        shoot(args.browser, files["logo.svg"], OUT / "logo.png", 512, 512)
        shoot(args.browser, social(faces), OUT / "social-preview.png", 1280, 640)
        for theme, c in (("light", LIGHT), ("dark", DARK)):
            still = Demo(faces, c, freeze=10).render()
            shoot(
                args.browser, still, OUT / f"demo-{theme}.png", Demo.W, Demo.H, scale=2, clear=True
            )
            gif(args.browser, faces, c, OUT / f"demo-{theme}.gif")


if __name__ == "__main__":
    main()
