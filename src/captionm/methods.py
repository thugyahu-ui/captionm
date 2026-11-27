from abc import ABC, abstractmethod
from typing import Callable
import textwrap
from PIL import Image, ImageColor, ImageDraw
from .emojis import draw_line, measure_line
from .styles import CaptionStyle


class CaptionRenderer(ABC):
    @abstractmethod
    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        ...

    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        return lambda frame: self.render(frame, text, style)


def _to_rgba(color, opacity: float = 1.0) -> tuple[int, int, int, int]:
    if isinstance(color, str):
        rgba = ImageColor.getcolor(color, "RGBA")
    elif len(color) == 3:
        rgba = (color[0], color[1], color[2], 255)
    else:
        rgba = tuple(color)
    alpha = max(0, min(255, int(rgba[3] * opacity)))
    return (rgba[0], rgba[1], rgba[2], alpha)


def _wrap_text(text: str, font, max_width: int) -> list[str]:
    avg_w = max(1, font.getlength("A"))
    max_chars = max(4, int(max_width / avg_w))
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        wrapped = textwrap.wrap(paragraph.strip(), width=max_chars)
        lines.extend(wrapped or [""])
    return lines or [""]


def _make_background(size: tuple[int, int], style: CaptionStyle) -> Image.Image:
    w, h = size
    bg_img = style.load_bg_image((w, h))
    if bg_img is not None:
        if style.bg_opacity < 1.0:
            alpha = bg_img.getchannel("A").point(lambda a: int(a * style.bg_opacity))
            bg_img.putalpha(alpha)
        base = bg_img
    else:
        base = Image.new("RGBA", (w, h), _to_rgba(style.bg_color, style.bg_opacity))

    if style.bg_radius > 0:
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, w - 1, h - 1), radius=style.bg_radius, fill=255
        )
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        out.paste(base, (0, 0), mask)
        return out
    return base


def _draw_lines(
    canvas: Image.Image,
    lines: list[str],
    font,
    box: tuple[int, int, int, int],
    style: CaptionStyle,
) -> None:
    x0, y0, bw, bh = box
    draw = ImageDraw.Draw(canvas)
    line_h = int(font.size * style.line_spacing)
    total_h = len(lines) * line_h
    pad_x = int(bw * style.margin_x)

    if style.valign == "top":
        y = y0 + int(font.size * style.padding_ratio)
    elif style.valign == "bottom":
        y = y0 + bh - total_h - int(font.size * style.padding_ratio)
    else:
        y = y0 + (bh - total_h) // 2

    for line in lines:
        w = measure_line(draw, line, font, style.render_emojis)
        if style.align == "left":
            x = x0 + pad_x
        elif style.align == "right":
            x = x0 + bw - w - pad_x
        else:
            x = x0 + (bw - w) / 2
        draw_line(
            canvas,
            draw,
            (x, y),
            line,
            font=font,
            fill=style.text_color,
            stroke_width=style.stroke_width,
            stroke_fill=style.stroke_color,
            render_emojis=style.render_emojis,
        )
        y += line_h


def _resolve_box(
    frame_size: tuple[int, int], area: tuple[float, float, float, float]
) -> tuple[int, int, int, int]:
    fw, fh = frame_size
    ax, ay, aw, ah = area
    if all(0.0 <= v <= 1.0 for v in area):
        return (int(ax * fw), int(ay * fh), max(1, int(aw * fw)), max(1, int(ah * fh)))
    return (int(ax), int(ay), max(1, int(aw)), max(1, int(ah)))


def _detect_bar_height(
    frame: Image.Image,
    position: str = "top",
    tolerance: int = 40,
    max_ratio: float = 0.5,
) -> int:
    rgb = frame.convert("RGB")
    w, h = rgb.size
    sample_w = min(w, 120)
    small = rgb.resize((sample_w, h), Image.Resampling.BILINEAR)
    px = small.load()

    max_scan = int(h * max_ratio)
    if max_scan < 12:
        return 0

    start_y = 0 if position == "top" else h - 1
    step = 1 if position == "top" else -1
    bg = px[0, start_y]

    edge_ok = sum(
        1
        for x in range(sample_w)
        if all(abs(px[x, start_y][c] - bg[c]) <= tolerance for c in range(3))
    )
    if edge_ok / sample_w < 0.85:
        return 0

    bar_h = 0
    margin = max(2, int(sample_w * 0.04))
    for i in range(max_scan):
        y = start_y + (i * step)
        left_ok = (
            sum(
                1
                for x in range(margin)
                if all(abs(px[x, y][c] - bg[c]) <= tolerance for c in range(3))
            )
            >= margin * 0.7
        )
        right_ok = (
            sum(
                1
                for x in range(sample_w - margin, sample_w)
                if all(abs(px[x, y][c] - bg[c]) <= tolerance for c in range(3))
            )
            >= margin * 0.7
        )

        if not (left_ok and right_ok):
            break

        bar_h = i + 1

    return bar_h if bar_h >= 12 else 0


class BarRenderer(CaptionRenderer):
    def __init__(self, position: str = "top"):
        self.position = position

    def _build_bar(self, width: int, text: str, style: CaptionStyle) -> Image.Image:
        text = text.upper() if style.uppercase else text
        font = style.load_font(width)
        max_text_w = max(20, int(width * (1.0 - 2 * style.margin_x)))
        lines = _wrap_text(text, font, max_text_w)

        line_h = int(font.size * style.line_spacing)
        pad = int(font.size * style.padding_ratio)
        bar_h = style.bar_height or ((len(lines) * line_h) + (pad * 2))
        if style.min_bar_height is not None:
            bar_h = max(bar_h, style.min_bar_height)
        if style.max_bar_height is not None:
            bar_h = min(bar_h, style.max_bar_height)

        bar = _make_background((width, max(1, bar_h)), style)
        _draw_lines(bar, lines, font, (0, 0, width, bar.height), style)
        return bar

    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        fw, fh = frame_size
        bar = self._build_bar(fw, text, style)
        bar_h = bar.height
        out_size = (fw, fh + bar_h)
        bg_fill = _to_rgba(style.bg_color, style.bg_opacity)
        position = self.position

        def apply(frame: Image.Image) -> Image.Image:
            canvas = Image.new("RGBA", out_size, bg_fill)
            if position == "top":
                canvas.paste(bar, (0, 0), bar)
                canvas.paste(frame, (0, bar_h), frame)
            else:
                canvas.paste(frame, (0, 0), frame)
                canvas.paste(bar, (0, fh), bar)
            return canvas

        return apply

    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        return self.prepare(frame.size, text, style)(frame)


class OverlayRenderer(CaptionRenderer):
    def __init__(self, position: str = "bottom"):
        self.position = position

    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        fw, fh = frame_size
        layer = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        text = text.upper() if style.uppercase else text
        font = style.load_font(fw)
        max_text_w = max(20, int(fw * (1.0 - 2 * style.margin_x)))
        lines = _wrap_text(text, font, max_text_w)

        line_h = int(font.size * style.line_spacing)
        total_h = len(lines) * line_h
        pad_y = int(fh * style.margin_y)

        if style.caption_area is not None:
            box = _resolve_box(frame_size, style.caption_area)
        else:
            box_h = total_h + int(font.size * style.padding_ratio)
            if self.position == "top":
                y0 = pad_y
            elif self.position == "center":
                y0 = (fh - box_h) // 2
            else:
                y0 = fh - box_h - pad_y
            box = (int(fw * style.margin_x), y0, max_text_w, box_h)

        if (
            style.bg_image is not None
            or (style.bg_opacity > 0 and _to_rgba(style.bg_color, style.bg_opacity)[3] > 0)
        ):
            if style.caption_area is not None or style.bg_image is not None or style.bg_radius > 0:
                bg = _make_background((box[2], box[3]), style)
                layer.paste(bg, (box[0], box[1]), bg)

        _draw_lines(layer, lines, font, box, style)

        def apply(frame: Image.Image) -> Image.Image:
            out = frame.copy()
            out.alpha_composite(layer)
            return out

        return apply

    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        return self.prepare(frame.size, text, style)(frame)


class AreaRenderer(CaptionRenderer):
    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        fw, fh = frame_size
        area = style.caption_area or (0.05, 0.05, 0.90, 0.20)
        bx, by, bw, bh = _resolve_box(frame_size, area)

        layer = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        bg = _make_background((bw, bh), style)
        layer.paste(bg, (bx, by), bg)

        text = text.upper() if style.uppercase else text
        font = style.load_font(bw)
        max_text_w = max(20, int(bw * (1.0 - 2 * style.margin_x)))
        lines = _wrap_text(text, font, max_text_w)
        _draw_lines(layer, lines, font, (bx, by, bw, bh), style)

        def apply(frame: Image.Image) -> Image.Image:
            out = frame.copy()
            out.alpha_composite(layer)
            return out

        return apply

    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        return self.prepare(frame.size, text, style)(frame)


class UncaptionRenderer(CaptionRenderer):
    def __init__(self, position: str = "top", tolerance: int = 40, height: int | None = None):
        self.position = position
        self.tolerance = tolerance
        self.height = height

    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        crop_h: int | None = self.height
        position = self.position
        tolerance = self.tolerance

        def apply(frame: Image.Image) -> Image.Image:
            nonlocal crop_h
            if crop_h is None:
                crop_h = _detect_bar_height(frame, position=position, tolerance=tolerance)
            if crop_h <= 0 or crop_h >= frame.height:
                return frame.copy()
            if position == "top":
                return frame.crop((0, crop_h, frame.width, frame.height))
            return frame.crop((0, 0, frame.width, frame.height - crop_h))

        return apply

    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        return self.prepare(frame.size, text, style)(frame)


class RecaptionRenderer(CaptionRenderer):
    def __init__(
        self,
        uncaption_position: str = "top",
        caption_method: str | CaptionRenderer = "top_bar",
        tolerance: int = 40,
        height: int | None = None,
    ):
        self.uncaption = UncaptionRenderer(uncaption_position, tolerance, height)
        self.caption_method = caption_method

    def prepare(
        self, frame_size: tuple[int, int], text: str, style: CaptionStyle
    ) -> Callable[[Image.Image], Image.Image]:
        uncap_apply = self.uncaption.prepare(frame_size, "", style)
        cap_renderer = (
            METHODS[self.caption_method]
            if isinstance(self.caption_method, str)
            else self.caption_method
        )
        cap_apply: Callable[[Image.Image], Image.Image] | None = None

        def apply(frame: Image.Image) -> Image.Image:
            nonlocal cap_apply
            cropped = uncap_apply(frame)
            if cap_apply is None:
                cap_apply = cap_renderer.prepare(cropped.size, text, style)
            out = cap_apply(cropped)
            cropped.close()
            return out

        return apply

    def render(self, frame: Image.Image, text: str, style: CaptionStyle) -> Image.Image:
        return self.prepare(frame.size, text, style)(frame)


METHODS: dict[str, CaptionRenderer] = {
    "top_bar": BarRenderer("top"),
    "bottom_bar": BarRenderer("bottom"),
    "overlay_top": OverlayRenderer("top"),
    "overlay_bottom": OverlayRenderer("bottom"),
    "overlay_center": OverlayRenderer("center"),
    "area": AreaRenderer(),
    "uncaption_top": UncaptionRenderer("top"),
    "uncaption_bottom": UncaptionRenderer("bottom"),
    "recaption_top": RecaptionRenderer("top", "top_bar"),
    "recaption_bottom": RecaptionRenderer("bottom", "bottom_bar"),
}
