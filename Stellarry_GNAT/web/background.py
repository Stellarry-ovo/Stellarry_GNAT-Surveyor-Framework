import re
from pathlib import Path
import os

UI_THEMES = {"light","dark","cream","matcha","peach","berry","seafoam","caramel","transparent","custom"}

BACKGROUND_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                    ".webp": "image/webp", ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm"}


def _background_settings(values):
    path = values.get("background_path", "")
    if not isinstance(path, str) or (path and (not Path(path).is_absolute()
            or path.startswith(("\\\\", "//")) or Path(path).suffix.lower() not in BACKGROUND_TYPES)):
        path = ""
    def bounded(key, limit, default=0):
        value = values.get(key, default)
        return max(0, min(limit, value)) if type(value) is int else default

    if type(values.get("background_blur")) is int:
        raw_blur = values["background_blur"]
        # Values above 2 are from the previous 0-100 slider.
        blur = max(0, raw_blur) if raw_blur <= 2 else (0 if raw_blur <= 25 else 1 if raw_blur <= 75 else 2)
    elif path and "media_blur" in values:
        legacy = round(bounded("media_blur", 32) * 100 / 32)
        blur = 0 if legacy <= 25 else 1 if legacy <= 75 else 2
    else:
        blur = bounded("desktop_blur", 2)
    def colour(key, default):
        value = values.get(key, default)
        return value.upper() if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value) else default

    edges = values.get("edge_brightness")
    return {"edge_brightness": {theme: max(0, min(100, value))
                                for theme, value in (edges.items() if isinstance(edges, dict) else ())
                                if theme in UI_THEMES and type(value) is int},
            "background_path": path,
            "background_blur": blur,
            "background_video_muted": values.get("background_video_muted") is not False,
            "background_transparency": bounded("background_transparency", 100, 56),
            "card_background_color": colour("card_background_color", "#132427"),
            "button_background_color": colour("button_background_color", "#112528"),
            "transparent_text_color": colour("transparent_text_color", "#F1F6FA"),
            "transparent_accent_color": colour("transparent_accent_color", "#39C5BB"),
            "button_background_transparency": bounded("button_background_transparency", 100, 52),
            "custom_page_color": colour("custom_page_color", "#E2EAF0"),
            "custom_card_color": colour("custom_card_color", "#EFF3F5"),
            "custom_button_color": colour("custom_button_color", "#EBF1F5"),
            "custom_text_color": colour("custom_text_color", "#1C3143"),
            "custom_accent_color": colour("custom_accent_color", "#66CCFF")}


MEDIA = {"image/png","image/jpeg","image/webp","image/gif","video/mp4","video/webm"}


def metadata(data):
    path = data / "appearance.media"
    if path.is_file():
        with path.open("rb") as media:
            kind = media.readline(48).strip().decode("ascii", "ignore")
            if kind in MEDIA:
                return {"kind":kind,"stamp":str(path.stat().st_mtime_ns)}
    return {}


def appearance(settings):
    result = _background_settings(settings)
    theme = settings.get("theme")
    result["theme"] = theme if isinstance(theme, str) and theme in UI_THEMES else "light"
    speed = str(settings.get("motion_speed", "1"))
    result["motion_speed"] = speed if speed in {"0","0.5","0.75","1","1.5","2"} else "1"
    return result


def color_scheme(settings):
    if settings.get("theme") == "custom":
        color = _background_settings(settings)["custom_card_color"]
        r,g,b = bytes.fromhex(color[1:])
        return "light" if 299*r + 587*g + 114*b >= 145000 else "dark"
    return "dark" if settings.get("theme") in ("dark","transparent") else "light"


def serve(handler, token):
    handler.state.agreement.require()
    if token != handler.state.token:
        return handler.send_error(403)
    selected = handler.state.settings.get("background_path")
    if not selected and not handler.state.settings.get("legacy_background", True):
        return handler.send_error(404)
    path = Path(selected) if selected else handler.state.data / "appearance.media"
    try:
        media = path.open("rb")
    except OSError:
        return handler.send_error(404)
    with media:
        if selected:
            kind = BACKGROUND_TYPES.get(path.suffix.lower())
        else:
            kind = media.readline(48).strip().decode("ascii")
        if kind not in MEDIA:
            return handler.send_error(415)
        offset = media.tell()
        size = os.fstat(media.fileno()).st_size - offset
        start, end = 0, size - 1
        requested = handler.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d{0,19})-(\d{0,19})", requested.strip())
            if match and any(match.groups()):
                left, right = match.groups()
                start = int(left) if left else max(0, size-int(right))
                if left and right:
                    end = min(end, int(right))
            else:
                start = size
            if start > end:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{size}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            handler.send_response(206)
            handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            handler.send_response(200)
        remaining = end-start+1
        handler.send_header("Accept-Ranges","bytes")
        handler.send_header("Content-Type",kind)
        handler.send_header("Content-Length",str(remaining))
        handler.send_header("Cache-Control","no-store")
        handler.end_headers()
        media.seek(offset+start)
        try:
            while remaining and not handler.state._closing.is_set():
                block = media.read(min(remaining, 256*1024))
                if not block:
                    break
                handler.wfile.write(block)
                remaining -= len(block)
        except ConnectionError:
            pass  # WebView cancels outstanding reads when seeking or switching themes.
