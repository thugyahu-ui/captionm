from functools import lru_cache
import io
import re
import urllib.request
from PIL import Image, ImageDraw

_DISCORD_EMOJI_RE = re.compile(r"<a?:[a-zA-Z0-9_]+:(\d+)>")
_UNICODE_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\u2600-\u27BF"
    "](?:\uFE0F|\U0001F3FB-\U0001F3FF|\u200D[\U0001F1E0-\U0001FAFF\u2600-\u27BF\uFE0F])*"
)
_TOKEN_RE = re.compile(f"({_DISCORD_EMOJI_RE.pattern}|{_UNICODE_EMOJI_RE.pattern})")


@lru_cache(maxsize=256)
def _fetch_emoji(url: str) -> Image.Image | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "captionm"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return Image.open(io.BytesIO(resp.read())).convert("RGBA")
    except Exception:
        return None


def _get_emoji_image(token: str) -> Image.Image | None:
    m = _DISCORD_EMOJI_RE.fullmatch(token)
    if m:
        return _fetch_emoji(f"https://cdn.discordapp.com/emojis/{m.group(1)}.png?size=128")

    codepoints = "-".join(f"{ord(c):x}" for c in token if ord(c) != 0xFE0F)
    return _fetch_emoji(
        f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{codepoints}.png"
    )


def tokenize(text: str) -> list[tuple[bool, str]]:
    tokens: list[tuple[bool, str]] = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > pos:
            tokens.append((False, text[pos:m.start()]))
        tokens.append((True, m.group(0)))
        pos = m.end()
    if pos < len(text):
        tokens.append((False, text[pos:]))
    return tokens


def measure_line(draw: ImageDraw.ImageDraw, line: str, font, render_emojis: bool = True) -> float:
    if not render_emojis:
        return draw.textlength(line, font=font)
    width = 0.0
    emoji_size = int(font.size * 1.05)
    for is_emoji, part in tokenize(line):
        if is_emoji:
            width += emoji_size
        else:
            width += draw.textlength(part, font=font)
    return width


def draw_line(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    pos: tuple[float, float],
    line: str,
    font,
    fill,
    stroke_width: int = 0,
    stroke_fill=None,
    render_emojis: bool = True,
) -> None:
    x, y = pos
    if not render_emojis:
        draw.text((x, y), line, fill=fill, font=font, stroke_width=stroke_width, stroke_fill=stroke_fill)
        return

    emoji_size = int(font.size * 1.05)
    for is_emoji, part in tokenize(line):
        if is_emoji:
            em = _get_emoji_image(part)
            if em is not None:
                resized = em.resize((emoji_size, emoji_size), Image.Resampling.LANCZOS)
                canvas.paste(resized, (int(x), int(y)), resized)
                x += emoji_size
                continue
        draw.text((x, y), part, fill=fill, font=font, stroke_width=stroke_width, stroke_fill=stroke_fill)
        x += draw.textlength(part, font=font)
