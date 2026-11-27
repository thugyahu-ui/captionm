import asyncio
from dataclasses import replace
import re
from urllib.parse import urlparse
import aiohttp
import discord
from .engine import caption_bytes
from .methods import CaptionRenderer, RecaptionRenderer, UncaptionRenderer
from .styles import CaptionStyle, EngineLimits

_URL_RE = re.compile(r"https?://\S+")


def _pick_media(msg: discord.Message) -> tuple[discord.Attachment | str | None, discord.Attachment | None, bool]:
    media = font = None
    force_gif = False

    for att in msg.attachments:
        if att.filename.lower().endswith((".ttf", ".otf")):
            font = font or att
        elif media is None:
            media = att

    if media is None:
        for e in msg.embeds:
            is_gifv = e.type == "gifv" or any(
                host in (e.url or "").lower() for host in ("tenor.com", "giphy.com")
            )
            url = (e.video and e.video.url) if is_gifv else None
            url = url or (e.image and e.image.url) or (e.video and e.video.url) or (e.thumbnail and e.thumbnail.url)
            if url:
                media = url
                force_gif = is_gifv
                break

    if media is None and msg.stickers:
        media = msg.stickers[0].url

    if media is None and msg.content:
        m = _URL_RE.search(msg.content)
        if m:
            media = m.group(0)

    return media, font, force_gif


async def _run(
    target: discord.Attachment | discord.Message,
    text: str,
    method: str | CaptionRenderer = "top_bar",
    style: CaptionStyle | None = None,
    limits: EngineLimits | None = None,
    font_attachment: discord.Attachment | None = None,
) -> discord.File | None:
    limits, style = limits or EngineLimits(), style or CaptionStyle()
    force_gif = False

    if isinstance(target, discord.Message):
        source, font_att, force_gif = _pick_media(target)
        if source is None and target.reference and target.reference.message_id:
            replied = await target.channel.fetch_message(target.reference.message_id)
            source, r_font, force_gif = _pick_media(replied)
            font_att = font_att or r_font
        if source is None:
            return None
        font_attachment = font_attachment or font_att
    else:
        source = target

    if font_attachment is not None:
        style = replace(style, font=await font_attachment.read())

    if isinstance(source, discord.Attachment):
        if limits.max_input_bytes is not None and source.size > limits.max_input_bytes:
            raise ValueError(f"Attachment too large ({source.size} > {limits.max_input_bytes} bytes).")
        raw, filename = await source.read(), source.filename
    else:
        async with aiohttp.ClientSession() as s, s.get(source, headers={"User-Agent": "captionm"}) as r:
            r.raise_for_status()
            raw = await r.read()
        if limits.max_input_bytes is not None and len(raw) > limits.max_input_bytes:
            raise ValueError(f"Media too large ({len(raw)} > {limits.max_input_bytes} bytes).")
        filename = urlparse(source).path.rsplit("/", 1)[-1] or None

    buf, ext = await asyncio.to_thread(
        caption_bytes,
        raw,
        text,
        method,
        style,
        limits,
        filename,
        "gif" if force_gif else None,
    )
    return discord.File(buf, filename=f"captioned.{ext}")


caption_attachment = _run
caption_message = _run


async def uncaption_attachment(
    target: discord.Attachment | discord.Message,
    position: str = "top",
    tolerance: int = 40,
    height: int | None = None,
    limits: EngineLimits | None = None,
) -> discord.File | None:
    return await _run(target, "", UncaptionRenderer(position, tolerance, height), limits=limits)


uncaption_message = uncaption_attachment


async def recaption_attachment(
    target: discord.Attachment | discord.Message,
    text: str,
    position: str = "top",
    method: str | CaptionRenderer = "top_bar",
    style: CaptionStyle | None = None,
    tolerance: int = 40,
    height: int | None = None,
    limits: EngineLimits | None = None,
    font_attachment: discord.Attachment | None = None,
) -> discord.File | None:
    renderer = RecaptionRenderer(position, method, tolerance, height)
    return await _run(target, text, renderer, style, limits, font_attachment)


recaption_message = recaption_attachment
