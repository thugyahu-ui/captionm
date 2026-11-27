import io
import time
from pathlib import Path
from PIL import Image, UnidentifiedImageError
from .methods import METHODS, CaptionRenderer, RecaptionRenderer, UncaptionRenderer
from .styles import CaptionStyle, EngineLimits

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

_IMAGE_FORMAT_MAP: dict[str, tuple[str, str]] = {
    "GIF": ("GIF", "gif"),
    "PNG": ("PNG", "png"),
    "JPEG": ("JPEG", "jpg"),
    "JPG": ("JPEG", "jpg"),
    "WEBP": ("WEBP", "webp"),
    "BMP": ("BMP", "bmp"),
    "TIFF": ("TIFF", "tiff"),
    "ICO": ("ICO", "ico"),
}

_VIDEO_FORMAT_MAP: dict[str, tuple[str, str, str]] = {
    "mp4": ("mp4", "libx264", "mp4"),
    "mov": ("mov", "libx264", "mov"),
    "mkv": ("matroska", "libx264", "mkv"),
    "matroska": ("matroska", "libx264", "mkv"),
    "webm": ("webm", "libvpx", "webm"),
    "avi": ("avi", "mpeg4", "avi"),
}


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError("Captioning exceeded the configured time limit.")


def _downscale(img: Image.Image, max_dim: int | None) -> Image.Image:
    if max_dim is None or max(img.width, img.height) <= max_dim:
        return img
    scale = max_dim / max(img.width, img.height)
    new_size = (max(2, int(img.width * scale)), max(2, int(img.height * scale)))
    return img.resize(new_size, Image.Resampling.LANCZOS)


def _apply_output_size(img: Image.Image, output_size: tuple[int, int] | None) -> Image.Image:
    if output_size is None:
        return img
    return img.resize(output_size, Image.Resampling.LANCZOS)


def _ensure_even(img: Image.Image) -> Image.Image:
    w = img.width + (img.width % 2)
    h = img.height + (img.height % 2)
    if (w, h) == img.size:
        return img
    canvas = Image.new("RGB", (w, h), (0, 0, 0))
    canvas.paste(img, (0, 0))
    return canvas


def _to_gif_frame(img: Image.Image) -> Image.Image:
    rgb = img.convert("RGB")
    try:
        return rgb.quantize(
            colors=256,
            method=Image.Quantize.LIBIMAGEQUANT,
            dither=Image.Dither.FLOYDSTEINBERG,
        )
    except Exception:
        return rgb.quantize(
            colors=256,
            method=Image.Quantize.FASTOCTREE,
            dither=Image.Dither.FLOYDSTEINBERG,
        )
    finally:
        rgb.close()


def _pick_video_output(filename: str | None, container_name: str) -> tuple[str, str, str]:
    if filename:
        ext = Path(filename).suffix.lower().lstrip(".")
        if ext in _VIDEO_FORMAT_MAP:
            return _VIDEO_FORMAT_MAP[ext]
    for token in container_name.lower().split(","):
        token = token.strip()
        if token in _VIDEO_FORMAT_MAP:
            return _VIDEO_FORMAT_MAP[token]
    return ("mp4", "libx264", "mp4")


def _caption_video(
    media_bytes: bytes,
    text: str,
    renderer: CaptionRenderer,
    style: CaptionStyle,
    limits: EngineLimits,
    deadline: float | None,
    filename: str | None = None,
    output_format: str | None = None,
) -> tuple[io.BytesIO, str]:
    try:
        import av
    except ImportError as exc:
        raise RuntimeError(
            "Video support requires PyAV. Install with: pip install av"
        ) from exc

    in_buf = io.BytesIO(media_bytes)
    out_buf = io.BytesIO()

    with av.open(in_buf) as in_container:
        if not in_container.streams.video:
            raise ValueError("Input file contains no video stream.")

        in_video = in_container.streams.video[0]
        fps = float(in_video.average_rate or 24)

        if output_format == "gif":
            gif_frames: list[Image.Image] = []
            apply_fn = None
            frame_count = 0
            duration_ms = max(20, int(1000 / min(fps, 30)))

            for frame in in_container.decode(video=0):
                _check_deadline(deadline)
                if limits.max_frames is not None and frame_count >= limits.max_frames:
                    break
                frame_count += 1

                pil_frame = _downscale(frame.to_image().convert("RGBA"), limits.max_dimension)
                if apply_fn is None:
                    apply_fn = renderer.prepare(pil_frame.size, text, style)

                captioned = _apply_output_size(apply_fn(pil_frame), style.output_size)
                gif_frames.append(_to_gif_frame(captioned))
                pil_frame.close()
                captioned.close()

            if not gif_frames:
                raise ValueError("No video frames decoded.")

            gif_frames[0].save(
                out_buf,
                format="GIF",
                save_all=True,
                append_images=gif_frames[1:],
                duration=duration_ms,
                loop=0,
                disposal=2,
            )
            for f in gif_frames:
                f.close()
            out_buf.seek(0)
            return out_buf, "gif"

        in_audio = in_container.streams.audio[0] if in_container.streams.audio else None
        out_fmt, out_codec, out_ext = _pick_video_output(filename, in_container.format.name)

        with av.open(out_buf, mode="w", format=out_fmt) as out_container:
            out_video = None
            out_audio = None
            if in_audio is not None:
                try:
                    out_audio = out_container.add_stream(template=in_audio)
                except Exception:
                    out_audio = None

            apply_fn = None
            frame_count = 0

            for packet in in_container.demux():
                _check_deadline(deadline)
                if packet.dts is None:
                    continue

                if out_audio is not None and packet.stream == in_audio:
                    try:
                        packet.stream = out_audio
                        out_container.mux(packet)
                    except Exception:
                        pass
                elif packet.stream == in_video:
                    for frame in packet.decode():
                        _check_deadline(deadline)
                        if limits.max_frames is not None and frame_count >= limits.max_frames:
                            break
                        frame_count += 1

                        pil_frame = _downscale(frame.to_image().convert("RGBA"), limits.max_dimension)
                        if apply_fn is None:
                            apply_fn = renderer.prepare(pil_frame.size, text, style)

                        captioned = _apply_output_size(apply_fn(pil_frame), style.output_size)
                        rgb = _ensure_even(captioned.convert("RGB"))

                        if out_video is None:
                            out_video = out_container.add_stream(out_codec, rate=in_video.average_rate or 30)
                            out_video.width = rgb.width
                            out_video.height = rgb.height
                            out_video.pix_fmt = "yuv420p"

                        new_frame = av.VideoFrame.from_image(rgb)
                        for out_pkt in out_video.encode(new_frame):
                            out_container.mux(out_pkt)

                        pil_frame.close()
                        captioned.close()
                        rgb.close()

                    if limits.max_frames is not None and frame_count >= limits.max_frames:
                        break

            if out_video is not None:
                for out_pkt in out_video.encode(None):
                    out_container.mux(out_pkt)

    out_buf.seek(0)
    return out_buf, out_ext


def caption_bytes(
    media_bytes: bytes,
    text: str,
    method: str | CaptionRenderer = "top_bar",
    style: CaptionStyle | None = None,
    limits: EngineLimits | None = None,
    filename: str | None = None,
    output_format: str | None = None,
) -> tuple[io.BytesIO, str]:
    style = style or CaptionStyle()
    limits = limits or EngineLimits()
    deadline = (
        time.monotonic() + limits.timeout_seconds
        if limits.timeout_seconds is not None
        else None
    )

    if limits.max_input_bytes is not None and len(media_bytes) > limits.max_input_bytes:
        raise ValueError(
            f"Input exceeds max_input_bytes ({limits.max_input_bytes} bytes)."
        )

    renderer = METHODS[method] if isinstance(method, str) else method

    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    if limits.max_pixels is not None:
        Image.MAX_IMAGE_PIXELS = limits.max_pixels
    try:
        img = Image.open(io.BytesIO(media_bytes))
    except UnidentifiedImageError:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels
        return _caption_video(
            media_bytes, text, renderer, style, limits, deadline, filename, output_format
        )
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels

    try:
        src_fmt = (img.format or "PNG").upper()
        n_frames = getattr(img, "n_frames", 1)
        out = io.BytesIO()

        if src_fmt == "GIF" or n_frames > 1:
            frames: list[Image.Image] = []
            durations: list[int] = []
            apply_fn = None
            target_frames = (
                min(n_frames, limits.max_frames)
                if limits.max_frames is not None
                else n_frames
            )

            for idx in range(target_frames):
                _check_deadline(deadline)
                try:
                    img.seek(idx)
                except EOFError:
                    break

                rgba = _downscale(img.convert("RGBA"), limits.max_dimension)
                if apply_fn is None:
                    apply_fn = renderer.prepare(rgba.size, text, style)

                rendered = _apply_output_size(apply_fn(rgba), style.output_size)
                rgba.close()

                if src_fmt == "GIF" or output_format == "gif":
                    frames.append(_to_gif_frame(rendered))
                    rendered.close()
                else:
                    frames.append(rendered)
                durations.append(int(img.info.get("duration", 100) or 100))

            if output_format == "gif" or src_fmt == "GIF":
                frames[0].save(
                    out,
                    format="GIF",
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=img.info.get("loop", 0),
                    disposal=2,
                )
                ext = "gif"
            elif src_fmt == "WEBP":
                frames[0].save(
                    out,
                    format="WEBP",
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=img.info.get("loop", 0),
                )
                ext = "webp"
            else:
                frames[0].save(
                    out,
                    format="PNG",
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=img.info.get("loop", 0),
                )
                ext = "png"

            for f in frames:
                f.close()
            out.seek(0)
            return out, ext

        rgba = _downscale(img.convert("RGBA"), limits.max_dimension)
        rendered = _apply_output_size(renderer.render(rgba, text, style), style.output_size)
        rgba.close()

        save_fmt, ext = _IMAGE_FORMAT_MAP.get(src_fmt, ("PNG", "png"))
        if save_fmt in ("JPEG", "BMP"):
            to_save = rendered.convert("RGB")
            to_save.save(out, format=save_fmt)
            to_save.close()
        else:
            rendered.save(out, format=save_fmt)
        rendered.close()

        out.seek(0)
        return out, ext
    finally:
        img.close()


def uncaption_bytes(
    media_bytes: bytes,
    position: str = "top",
    tolerance: int = 40,
    height: int | None = None,
    limits: EngineLimits | None = None,
    filename: str | None = None,
    output_format: str | None = None,
) -> tuple[io.BytesIO, str]:
    return caption_bytes(
        media_bytes,
        "",
        method=UncaptionRenderer(position=position, tolerance=tolerance, height=height),
        limits=limits,
        filename=filename,
        output_format=output_format,
    )


def recaption_bytes(
    media_bytes: bytes,
    text: str,
    position: str = "top",
    method: str | CaptionRenderer = "top_bar",
    style: CaptionStyle | None = None,
    tolerance: int = 40,
    height: int | None = None,
    limits: EngineLimits | None = None,
    filename: str | None = None,
    output_format: str | None = None,
) -> tuple[io.BytesIO, str]:
    return caption_bytes(
        media_bytes,
        text,
        method=RecaptionRenderer(
            uncaption_position=position,
            caption_method=method,
            tolerance=tolerance,
            height=height,
        ),
        style=style,
        limits=limits,
        filename=filename,
        output_format=output_format,
    )
