"""
Screen & webcam capture for FRIDAY vision (multi-monitor & OS-context aware).

Provides the capture entry points main.py and computer_control.py use:
  - `_capture_screens()`         — crisp per-monitor JPEG frames (LANCZOS, 1440px edge)
  - `_capture_screen()`          — single-image fallback (specific monitor or full desktop)
  - `list_screens()`             — physical monitors sorted left-to-right with geometry/labels
  - `get_screen_context()`       — live OS context: active window, cursor position & monitor,
                                   and visible windows grouped by monitor
  - `_capture_virtual_desktop()` — full virtual desktop PIL image + bounding rect
  - `_capture_camera()`          — webcam capture
"""
from __future__ import annotations

import io
import json
import platform
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

from core.lazyimport import LazyModule, installed

_CV2 = installed("cv2")
cv2 = LazyModule("cv2")

try:
    import mss
    import mss.tools
    _MSS = True
except ImportError:
    _MSS = False

try:
    import PIL.Image
    _PIL = True
except ImportError:
    _PIL = False


# ── Windows Per-Monitor DPI Awareness v2 ─────────────────────────────────────
# Without Per-Monitor DPI awareness, Windows virtualizes cursor & window
# coordinates whenever any display uses 125%/150% scaling, making clicks miss
# by hundreds of pixels compared to mss physical screen pixels.
_DPI_SET = False


def ensure_dpi_awareness() -> None:
    global _DPI_SET
    if _DPI_SET or platform.system() != "Windows":
        return
    _DPI_SET = True
    try:
        import ctypes
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            return
        except Exception:
            pass
        user32.SetProcessDPIAware()
    except Exception:
        pass


ensure_dpi_awareness()


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE        = _base_dir()
_CONFIG_PATH = _BASE / "config" / "api_keys.json"


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_config_key(key: str, value) -> None:
    try:
        cfg = _load_config()
        cfg[key] = value
        _CONFIG_PATH.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    except Exception as e:
        print(f"[Vision] ⚠️  Could not save config key '{key}': {e}")


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()


# High-clarity per-monitor capture settings:
# 1440px max long edge + LANCZOS resampling + JPEG 88 keeps small UI text,
# buttons, tabs, and code legible on both landscape (1440x810) and portrait (810x1440) screens.
_IMG_MAX_W    = 1440
_IMG_MAX_H    = 1440
_COMBINED_MAX = 2560
_JPEG_Q       = 88


def _open_mss():
    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")
    ensure_dpi_awareness()
    ctor = getattr(mss, "MSS", None) or mss.mss
    return ctor()


def _resample_filter():
    if not _PIL:
        return 0
    resampling = getattr(PIL.Image, "Resampling", PIL.Image)
    return getattr(resampling, "LANCZOS", getattr(PIL.Image, "LANCZOS", PIL.Image.BILINEAR))


def _compress_pil(
    img: "PIL.Image.Image",
    max_w: int = _IMG_MAX_W,
    max_h: int = _IMG_MAX_H,
    quality: int = _JPEG_Q,
) -> tuple[bytes, str]:
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    if rgb.width > max_w or rgb.height > max_h:
        rgb = rgb.copy()
        rgb.thumbnail((max_w, max_h), _resample_filter())
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue(), "image/jpeg"


def _compress(
    img_bytes: bytes,
    source_format: str = "PNG",
    max_w: int = _IMG_MAX_W,
    max_h: int = _IMG_MAX_H,
) -> tuple[bytes, str]:
    if not _PIL:
        return img_bytes, f"image/{source_format.lower()}"

    try:
        img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
        return _compress_pil(img, max_w=max_w, max_h=max_h)
    except Exception as e:
        print(f"[Vision] ⚠️  Image compress failed: {e}")
        return img_bytes, f"image/{source_format.lower()}"


def _grab_rect_bytes(
    sct,
    rect: dict,
    max_w: int = _IMG_MAX_W,
    max_h: int = _IMG_MAX_H,
    quality: int = _JPEG_Q,
) -> tuple[bytes, str]:
    try:
        shot = sct.grab(rect)
        if _PIL:
            img = PIL.Image.frombytes("RGB", shot.size, shot.rgb)
            return _compress_pil(img, max_w=max_w, max_h=max_h, quality=quality)
        png = mss.tools.to_png(shot.rgb, shot.size)
        return png, "image/png"
    except Exception as mss_err:
        if _PIL:
            try:
                from PIL import ImageGrab
                bbox = (
                    int(rect["left"]),
                    int(rect["top"]),
                    int(rect["left"]) + int(rect["width"]),
                    int(rect["top"]) + int(rect["height"]),
                )
                img = ImageGrab.grab(bbox=bbox, all_screens=True)
                return _compress_pil(img, max_w=max_w, max_h=max_h, quality=quality)
            except Exception:
                pass
        raise mss_err


def _enumerate_monitors(sct) -> list[dict]:
    """Return physical monitors sorted left-to-right with human-readable labels."""
    raw = sct.monitors
    if not raw:
        return []
    phys = list(raw[1:]) if len(raw) > 1 else [raw[0]]
    phys.sort(key=lambda m: (int(m.get("left", 0)), int(m.get("top", 0))))

    count = len(phys)
    result: list[dict] = []
    for idx, m in enumerate(phys, start=1):
        left = int(m.get("left", 0))
        top = int(m.get("top", 0))
        width = int(m.get("width", 0))
        height = int(m.get("height", 0))
        is_primary = bool(m.get("is_primary")) or (left == 0 and top == 0)
        orientation = "vertical" if height > width else "horizontal"

        if count == 1:
            pos = "única"
        elif count == 2:
            pos = "esquerda" if idx == 1 else "direita"
        elif count == 3:
            pos = "esquerda" if idx == 1 else ("centro" if idx == 2 else "direita")
        else:
            pos = f"posição {idx} de {count}"

        primary_tag = ", PRINCIPAL" if is_primary else ""
        label = f"Tela {idx} ({pos}{primary_tag}, {orientation}, {width}x{height})"
        result.append({
            "index": idx,
            "rect": {"left": left, "top": top, "width": width, "height": height},
            "left": left,
            "top": top,
            "width": width,
            "height": height,
            "is_primary": is_primary,
            "position": pos,
            "orientation": orientation,
            "label": label,
        })
    return result


def list_screens() -> list[dict]:
    """Return metadata for all connected physical monitors (sorted left-to-right)."""
    with _open_mss() as sct:
        return _enumerate_monitors(sct)


def monitor_for_point(x: int, y: int, monitors: list[dict] | None = None) -> dict | None:
    """Return the monitor dict containing virtual coordinate (x, y), or nearest."""
    mons = monitors if monitors is not None else list_screens()
    if not mons:
        return None
    for m in mons:
        if (m["left"] <= x < m["left"] + m["width"]
                and m["top"] <= y < m["top"] + m["height"]):
            return m
    # Nearest monitor center fallback
    return min(
        mons,
        key=lambda m: (x - (m["left"] + m["width"] / 2)) ** 2 + (y - (m["top"] + m["height"] / 2)) ** 2,
    )


def get_cursor_info(monitors: list[dict] | None = None) -> dict[str, Any]:
    """Return DPI-aware cursor coordinates and which monitor it currently sits on."""
    ensure_dpi_awareness()
    x, y = 0, 0
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes
            pt = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                x, y = int(pt.x), int(pt.y)
        except Exception:
            pass
    mon = monitor_for_point(x, y, monitors)
    return {
        "x": x,
        "y": y,
        "monitor_index": mon["index"] if mon else 1,
        "monitor_label": mon["label"] if mon else "Tela 1",
    }


def list_visible_windows(monitors: list[dict] | None = None) -> list[dict[str, Any]]:
    """
    Enumerate visible non-minimized top-level windows with titles, bounds,
    focus flag, and which monitor each window occupies (Windows native, <5ms).
    """
    if platform.system() != "Windows":
        return []
    ensure_dpi_awareness()
    mons = monitors if monitors is not None else list_screens()
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        fg_hwnd = int(user32.GetForegroundWindow() or 0)
        windows: list[dict[str, Any]] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080

        def _cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if exstyle & WS_EX_TOOLWINDOW:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = (buf.value or "").strip()
                if not title or title in ("Program Manager", "Windows Input Experience"):
                    return True
                rect = wintypes.RECT()
                if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return True
                w = int(rect.right - rect.left)
                h = int(rect.bottom - rect.top)
                if w < 60 or h < 40:
                    return True
                cx = int(rect.left + w // 2)
                cy = int(rect.top + h // 2)
                mon = monitor_for_point(cx, cy, mons)
                windows.append({
                    "hwnd": int(hwnd),
                    "title": title,
                    "left": int(rect.left),
                    "top": int(rect.top),
                    "width": w,
                    "height": h,
                    "is_active": int(hwnd) == fg_hwnd,
                    "monitor_index": mon["index"] if mon else 1,
                    "monitor_label": mon["label"] if mon else "Tela 1",
                })
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return windows
    except Exception as exc:
        print(f"[Vision] ⚠️  Window context unavailable: {exc}")
        return []


def get_screen_context() -> str:
    """
    Build a concise, high-signal OS desktop summary (cursor location, active window,
    and visible windows per monitor) to accompany screenshots so FRIDAY understands
    screen layout with zero ambiguity.
    """
    try:
        mons = list_screens()
    except Exception:
        return ""

    cur = get_cursor_info(mons)
    wins = list_visible_windows(mons)
    active = next((w for w in wins if w["is_active"]), None)

    lines: list[str] = ["[CONTEXTO DO DESKTOP EM TEMPO REAL]"]
    lines.append(f"- Cursor do mouse: ({cur['x']}, {cur['y']}) na {cur['monitor_label']}")
    if active:
        lines.append(f"- Janela em foco: \"{active['title'][:90]}\" na Tela {active['monitor_index']}")

    by_mon: dict[int, list[str]] = {m["index"]: [] for m in mons}
    for w in wins:
        idx = w["monitor_index"]
        if idx in by_mon and len(by_mon[idx]) < 6:
            tag = " [ATIVA]" if w["is_active"] else ""
            by_mon[idx].append(f"\"{w['title'][:70]}\"{tag}")

    for m in mons:
        wlist = by_mon.get(m["index"], [])
        summary = ", ".join(wlist) if wlist else "área de trabalho / sem janelas visíveis"
        lines.append(f"- {m['label']}: {summary}")

    return "\n".join(lines)


def _select_monitors(monitors: list[dict], monitor: int | str | None) -> list[dict]:
    """Resolve a monitor selector ('all', '1', '2', '3', 'primary', 'left', 'center', 'right')."""
    if not monitors:
        return []
    if monitor is None:
        return monitors

    raw = str(monitor).strip().lower()
    if raw in ("", "all", "todas", "todos", "0", "both", "ambas", "todas as telas"):
        return monitors

    if raw in ("primary", "principal", "main", "padrao", "padrão"):
        prim = [m for m in monitors if m["is_primary"]]
        return prim or [monitors[0]]

    if raw in ("left", "esquerda", "esq", "monitor esquerdo", "tela esquerda"):
        return [monitors[0]]

    if raw in ("right", "direita", "dir", "monitor direito", "tela direita"):
        return [monitors[-1]]

    if raw in ("center", "centre", "centro", "meio", "middle", "central", "tela central", "tela do meio"):
        return [monitors[len(monitors) // 2]]

    match = re.search(r"(\d+)", raw)
    if match:
        idx = int(match.group(1))
        if idx == 0:
            return monitors
        for m in monitors:
            if m["index"] == idx:
                return [m]

    return monitors


def _capture_screens_with_meta(
    monitor: int | str | None = None,
    max_edge: int = _IMG_MAX_W,
    quality: int = _JPEG_Q,
) -> list[dict[str, Any]]:
    """
    Capture selected monitors and return rich metadata dicts:
    {'bytes', 'mime_type', 'label', 'index', 'left', 'top', 'width', 'height', 'is_primary', 'position'}.
    """
    with _open_mss() as sct:
        monitors = _enumerate_monitors(sct)
        if not monitors:
            mon0 = dict(sct.monitors[0])
            shot_bytes, mime = _grab_rect_bytes(sct, mon0, max_w=max_edge, max_h=max_edge, quality=quality)
            return [{
                "bytes": shot_bytes,
                "mime_type": mime,
                "label": "Tela 1",
                "index": 1,
                "left": int(mon0.get("left", 0)),
                "top": int(mon0.get("top", 0)),
                "width": int(mon0.get("width", 0)),
                "height": int(mon0.get("height", 0)),
                "is_primary": True,
                "position": "única",
            }]

        targets = _select_monitors(monitors, monitor)
        out: list[dict[str, Any]] = []
        last_err: Exception | None = None
        for m in targets:
            try:
                img_b, mime = _grab_rect_bytes(sct, m["rect"], max_w=max_edge, max_h=max_edge, quality=quality)
                entry = dict(m)
                entry["bytes"] = img_b
                entry["mime_type"] = mime
                out.append(entry)
            except Exception as e:
                last_err = e
                print(f"[Vision] ⚠️  Failed to capture {m['label']}: {e}")
        if not out and last_err is not None:
            raise last_err
        return out


def _capture_screens(monitor: int | str | None = None) -> list[tuple[bytes, str, str]]:
    """
    Capture all connected monitors (default) or a specific monitor.
    Returns a list of (image_bytes, mime_type, label) tuples, one per captured screen.
    """
    entries = _capture_screens_with_meta(monitor=monitor)
    return [(e["bytes"], e["mime_type"], e["label"]) for e in entries]


def _capture_screen(monitor: int | str | None = None) -> tuple[bytes, str]:
    """
    Backwards-compatible single-image screen capture.
    - When `monitor` selects a single screen (e.g. 1, 2, 3, 'primary'), captures that screen.
    - When `monitor` is None or 'all', captures the full virtual desktop (all monitors combined).
    """
    with _open_mss() as sct:
        monitors = _enumerate_monitors(sct)
        if monitor is not None and str(monitor).strip().lower() not in ("", "all", "todas", "todos", "0"):
            targets = _select_monitors(monitors, monitor)
            if len(targets) == 1:
                return _grab_rect_bytes(sct, targets[0]["rect"])
        return _grab_rect_bytes(sct, sct.monitors[0], max_w=_COMBINED_MAX, max_h=_COMBINED_MAX)


def _capture_virtual_desktop() -> tuple["PIL.Image.Image", dict]:
    """
    Capture the entire virtual desktop spanning all connected monitors as a PIL Image,
    along with its virtual bounding rect {'left', 'top', 'width', 'height'}.
    """
    if not _PIL:
        raise RuntimeError("Pillow (PIL) is not installed.")
    with _open_mss() as sct:
        mon0 = dict(sct.monitors[0])
        rect = {
            "left": int(mon0["left"]),
            "top": int(mon0["top"]),
            "width": int(mon0["width"]),
            "height": int(mon0["height"]),
        }
        try:
            shot = sct.grab(mon0)
            img = PIL.Image.frombytes("RGB", shot.size, shot.rgb)
            return img, rect
        except Exception:
            from PIL import ImageGrab
            bbox = (rect["left"], rect["top"], rect["left"] + rect["width"], rect["top"] + rect["height"])
            img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
            return img, rect


def _cv2_backend() -> int:
    """Return the best OpenCV camera backend for the current OS."""
    if not _CV2:
        return 0
    os_name = _get_os()
    if os_name == "windows":
        return cv2.CAP_DSHOW
    if os_name == "mac":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_ANY


def _probe_camera(index: int, backend: int, warmup: int = 5) -> bool:
    if not _CV2:
        return False
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return False
    for _ in range(warmup):
        cap.read()
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        return False
    return bool(np.mean(frame) > 8)


def _detect_camera_index() -> int:
    backend = _cv2_backend()
    print("[Vision] 🔍 Auto-detecting camera...")
    for idx in range(6):
        if _probe_camera(idx, backend):
            print(f"[Vision] ✅ Camera found at index {idx}")
            _save_config_key("camera_index", idx)
            return idx
        print(f"[Vision] ⚠️  Camera index {idx}: no usable frame")

    print("[Vision] ⚠️  No camera found — defaulting to index 0")
    _save_config_key("camera_index", 0)
    return 0


def _get_camera_index() -> int:
    cfg = _load_config()
    if "camera_index" in cfg:
        return int(cfg["camera_index"])
    return _detect_camera_index()


def _capture_camera() -> tuple[bytes, str]:
    if not _CV2:
        raise RuntimeError("OpenCV (cv2) is not installed. Run: pip install opencv-python")

    index   = _get_camera_index()
    backend = _cv2_backend()
    cap     = cv2.VideoCapture(index, backend)

    if not cap.isOpened():
        raise RuntimeError(f"Camera index {index} could not be opened.")

    for _ in range(10):
        cap.read()

    ret, frame = cap.read()
    cap.release()

    if not ret or frame is None:
        raise RuntimeError("Camera returned no frame.")

    if _PIL:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        return _compress_pil(img, max_w=1280, max_h=720)

    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, _JPEG_Q])
    return buf.tobytes(), "image/jpeg"
