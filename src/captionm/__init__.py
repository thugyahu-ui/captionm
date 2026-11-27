from .engine import caption_bytes, recaption_bytes, uncaption_bytes
from .methods import (
    METHODS,
    AreaRenderer,
    BarRenderer,
    CaptionRenderer,
    OverlayRenderer,
    RecaptionRenderer,
    UncaptionRenderer,
)
from .styles import CaptionStyle, EngineLimits

__all__ = [
    "caption_bytes",
    "uncaption_bytes",
    "recaption_bytes",
    "CaptionStyle",
    "EngineLimits",
    "CaptionRenderer",
    "BarRenderer",
    "OverlayRenderer",
    "AreaRenderer",
    "UncaptionRenderer",
    "RecaptionRenderer",
    "METHODS",
]

try:
    from .discord_ext import (
        caption_attachment,
        caption_message,
        recaption_attachment,
        recaption_message,
        uncaption_attachment,
        uncaption_message,
    )
    __all__.extend([
        "caption_attachment",
        "caption_message",
        "uncaption_attachment",
        "uncaption_message",
        "recaption_attachment",
        "recaption_message",
    ])
except ImportError:
    pass
