from dataclasses import dataclass
from pathlib import Path
import io
import sys
from PIL import Image, ImageFont

FontSource = str | Path | bytes | None
ImageSource = str | Path | bytes | Image.Image | None
Color = tuple[int, int, int] | tuple[int, int, int, int] | str

_WARNED_DEFAULT_FONT = False


@dataclass
class EngineLimits:
    max_input_bytes: int | None = None
    max_pixels: int | None = None
    max_dimension: int | None = None
    max_frames: int | None = None
    timeout_seconds: float | None = None


@dataclass
class CaptionStyle:
    font: FontSource = None
    font_size: int | None = None
    font_scale: float = 0.10
    text_color: Color = (0, 0, 0, 255)
    bg_color: Color = (255, 255, 255, 255)
    bg_image: ImageSource = None
    bg_opacity: float = 1.0
    bg_radius: int = 0
    stroke_width: int = 0
    stroke_color: Color = (0, 0, 0, 255)
    align: str = "center"
    valign: str = "center"
    padding_ratio: float = 0.6
    margin_x: float = 0.05
    margin_y: float = 0.05
    line_spacing: float = 1.22
    uppercase: bool = False
    render_emojis: bool = True
    bar_height: int | None = None
    min_bar_height: int | None = None
    max_bar_height: int | None = None
    caption_area: tuple[float, float, float, float] | None = None
    output_size: tuple[int, int] | None = None

    def load_font(self, image_width: int) -> ImageFont.FreeTypeFont:
        global _WARNED_DEFAULT_FONT
        size = self.font_size or max(16, int(image_width * self.font_scale))

        if isinstance(self.font, (str, Path)):
            p = Path(self.font).expanduser().resolve()
            if not p.is_file():
                raise FileNotFoundError(f"Font file not found at: {p}")
            return ImageFont.truetype(str(p), size)

        if isinstance(self.font, bytes):
            return ImageFont.truetype(io.BytesIO(self.font), size)

        cwd = Path.cwd()
        for search_dir in (cwd / "fonts", cwd):
            if search_dir.is_dir():
                for pattern in ("*.ttf", "*.otf"):
                    matches = sorted(search_dir.glob(pattern))
                    if matches:
                        return ImageFont.truetype(str(matches[0]), size)

        if not _WARNED_DEFAULT_FONT:
            print(
                "[captionm] No custom font provided or found in your bot folder; "
                "using the built-in package font.",
                file=sys.stderr,
            )
            _WARNED_DEFAULT_FONT = True

        pkg_fonts = Path(__file__).resolve().parent / "fonts"
        if pkg_fonts.is_dir():
            for pattern in ("*.ttf", "*.otf"):
                matches = sorted(pkg_fonts.glob(pattern))
                if matches:
                    return ImageFont.truetype(str(matches[0]), size)

        return ImageFont.load_default(size=size)

    def load_bg_image(self, size: tuple[int, int]) -> Image.Image | None:
        if self.bg_image is None:
            return None
        if isinstance(self.bg_image, Image.Image):
            img = self.bg_image.convert("RGBA")
        elif isinstance(self.bg_image, bytes):
            img = Image.open(io.BytesIO(self.bg_image)).convert("RGBA")
        else:
            p = Path(self.bg_image).expanduser().resolve()
            if not p.is_file():
                raise FileNotFoundError(f"Background image not found at: {p}")
            img = Image.open(p).convert("RGBA")
        return img.resize(size, Image.Resampling.LANCZOS)
