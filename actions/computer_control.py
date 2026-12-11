#computer_control.py
import io
import json
import platform
import re
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path

from core import appidentity, outcome
from core.lazyimport import LazyModule, installed

# pyautogui and pyperclip are imported on first USE, not at launch — see
# core/lazyimport.py for why and for what stays the same. The flags still mean
# "is it installed?" and still answer without importing anything.
_PYAUTOGUI = installed("pyautogui")
_PYPERCLIP = installed("pyperclip")


def _configure_pyautogui(module) -> None:
    """Settings that used to sit beside the import, run once when it happens."""
    module.FAILSAFE = True
    module.PAUSE    = 0.05


pyautogui = LazyModule("pyautogui", _configure_pyautogui)
pyperclip = LazyModule("pyperclip")

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    return _load_config().get("gemini_api_key", "")

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _default_desktop_dir() -> Path:
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_DESKTOPDIRECTORY = 0x0010
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
                p = Path(buf.value)
                if p.exists():
                    return p
        except Exception:
            pass
    return Path.home() / "Desktop"


def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = _default_desktop_dir() / "friday_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    """Refuse early, with the sentence that says what to install.

    The import itself is the module `__getattr__`'s job; this stays exactly
    what it was — the check that turns a missing optional dependency into an
    instruction rather than a traceback.
    """
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


def _require_pyperclip() -> bool:
    """Is the clipboard usable? Returns a bool rather than raising, because
    every caller already has a hotkey fallback written for the case where it
    is not — turning that into an exception would break the path built to
    survive it."""
    return _PYPERCLIP

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity through the database-backed memory API."""
    from memory.memory_manager import load_memory
    identity = load_memory().get("identity", {})
    return {key: value.get("value", "") if isinstance(value, dict) else str(value)
            for key, value in identity.items()}

def _win_move_cursor(x: int, y: int, duration: float = 0.14) -> None:
    """DPI-aware multi-monitor cursor move via Win32 SetCursorPos (supports negative X/Y)."""
    from actions.screen_processor import ensure_dpi_awareness
    ensure_dpi_awareness()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    tx, ty = int(round(x)), int(round(y))
    if duration > 0.01:
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            sx, sy = int(pt.x), int(pt.y)
            dist = ((tx - sx) ** 2 + (ty - sy) ** 2) ** 0.5
            steps = max(4, min(20, int(dist / 60)))
            step_sleep = duration / steps
            for i in range(1, steps + 1):
                t = i / steps
                # Smooth ease-out curve
                e = 1.0 - (1.0 - t) ** 2
                nx = int(round(sx + (tx - sx) * e))
                ny = int(round(sy + (ty - sy) * e))
                user32.SetCursorPos(nx, ny)
                time.sleep(step_sleep)
    user32.SetCursorPos(tx, ty)


def _win_mouse_click(x: int | None = None, y: int | None = None, button: str = "left", clicks: int = 1) -> None:
    """DPI-aware multi-monitor mouse click via Win32 SetCursorPos + mouse_event."""
    import ctypes
    if x is not None and y is not None:
        _win_move_cursor(x, y, duration=0.12)
        time.sleep(0.04)

    user32 = ctypes.windll.user32
    btn = (button or "left").lower().strip()
    if btn == "right":
        down, up = 0x0008, 0x0010   # MOUSEEVENTF_RIGHTDOWN / RIGHTUP
    elif btn == "middle":
        down, up = 0x0020, 0x0040   # MOUSEEVENTF_MIDDLEDOWN / MIDDLEUP
    else:
        down, up = 0x0002, 0x0004   # MOUSEEVENTF_LEFTDOWN / LEFTUP

    for i in range(max(1, int(clicks))):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.025)
        user32.mouse_event(up, 0, 0, 0, 0)
        if i + 1 < clicks:
            time.sleep(0.07)


def _win_mouse_drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.4) -> None:
    """DPI-aware multi-monitor drag via Win32 SetCursorPos + mouse_event."""
    import ctypes
    user32 = ctypes.windll.user32
    _win_move_cursor(x1, y1, duration=0.12)
    time.sleep(0.05)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.05)
    _win_move_cursor(x2, y2, duration=max(0.15, float(duration)))
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP


def _paste_unicode(text: str) -> bool:
    """Paste any Unicode/Portuguese string reliably while preserving previous clipboard."""
    if not _require_pyperclip():
        return False
    prev = None
    try:
        prev = pyperclip.paste()
    except Exception:
        prev = None
    try:
        pyperclip.copy(text)
        time.sleep(0.06)
        _require_pyautogui()
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        time.sleep(0.10)
        return True
    finally:
        if prev is not None:
            try:
                pyperclip.copy(prev)
            except Exception:
                pass


def _type(text: str, interval: float = 0.025) -> str:
    text = str(text or "")
    if not text:
        return "Nothing to type"
    _require_pyautogui()
    time.sleep(0.15)
    has_non_ascii = any(ord(ch) > 127 for ch in text)
    if (has_non_ascii or len(text) > 16) and _paste_unicode(text):
        return f"Typed (Unicode): {text[:60]}{'…' if len(text) > 60 else ''}"
    pyautogui.typewrite(text, interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _smart_type(text: str, clear_first: bool = True, press_enter: bool = False) -> str:
    text = str(text or "")
    _require_pyautogui()
    if clear_first:
        _clear_field()
        time.sleep(0.08)

    if _paste_unicode(text):
        res = f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"
    else:
        pyautogui.typewrite(text, interval=0.03)
        res = f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"

    if press_enter:
        time.sleep(0.08)
        pyautogui.press("enter")
        res += " + Enter"
    return res


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    if platform.system() == "Windows":
        ix = int(round(float(x))) if x is not None else None
        iy = int(round(float(y))) if y is not None else None
        _win_mouse_click(ix, iy, button=button, clicks=clicks)
        if ix is not None and iy is not None:
            return f"{'Double-c' if clicks == 2 else 'C'}licked ({ix}, {iy}) [{button}]"
        return f"Clicked at current position [{button}]"
    _require_pyautogui()
    if x is not None and y is not None:
        pyautogui.click(x, y, button=button, clicks=clicks)
        return f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return f"Clicked at current position [{button}]"


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3, x=None, y=None) -> str:
    if x is not None and y is not None:
        _move(int(round(float(x))), int(round(float(y))), duration=0.10)
    _require_pyautogui()
    vertical = direction in ("up", "down")
    clicks   = int(amount) * (120 if platform.system() == "Windows" else 1)
    if direction in ("down", "left"):
        clicks = -abs(clicks)
    else:
        clicks = abs(clicks)
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.16) -> str:
    ix, iy = int(round(float(x))), int(round(float(y)))
    if platform.system() == "Windows":
        _win_move_cursor(ix, iy, duration=duration)
        return f"Mouse → ({ix}, {iy})"
    _require_pyautogui()
    pyautogui.moveTo(ix, iy, duration=duration)
    return f"Mouse → ({ix}, {iy})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.4) -> str:
    ix1, iy1, ix2, iy2 = int(round(float(x1))), int(round(float(y1))), int(round(float(x2))), int(round(float(y2)))
    if platform.system() == "Windows":
        _win_mouse_drag(ix1, iy1, ix2, iy2, duration=duration)
        return f"Dragged ({ix1},{iy1}) → ({ix2},{iy2})"
    _require_pyautogui()
    pyautogui.moveTo(ix1, iy1, duration=0.2)
    pyautogui.dragTo(ix2, iy2, duration=duration, button="left")
    return f"Dragged ({ix1},{iy1}) → ({ix2},{iy2})"


def _clipboard_get() -> str:
    if _require_pyperclip():
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _require_pyperclip():
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    path = _safe_screenshot_path(save_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from actions.screen_processor import _capture_virtual_desktop
        img, rect = _capture_virtual_desktop()
        img.save(str(path))
        return f"Screenshot of all monitors ({rect['width']}x{rect['height']}) saved: {path}"
    except Exception:
        _require_pyautogui()
        img = pyautogui.screenshot()
        img.save(str(path))
        return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    select_key = "command" if _get_os() == "mac" else "ctrl"
    pyautogui.hotkey(select_key, "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _focus_window(title: str) -> str:
    os_name = _get_os()
    title_q = (title or "").strip()
    if not title_q:
        return "No window title provided."

    if os_name == "windows":
        try:
            import ctypes
            from actions.screen_processor import list_visible_windows

            needle = appidentity.fold(title_q)
            wins = list_visible_windows()
            best = None
            for w in wins:
                ft = appidentity.fold(w["title"])
                if needle == ft:
                    best = w
                    break
                if needle and needle in ft and best is None:
                    best = w
            if best:
                user32 = ctypes.windll.user32
                hwnd = best["hwnd"]
                SW_RESTORE = 9
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, SW_RESTORE)
                # Alt-key nudge bypasses Windows foreground lock reliably
                user32.keybd_event(0x12, 0, 0, 0)
                user32.keybd_event(0x12, 0, 2, 0)
                user32.SetForegroundWindow(hwnd)
                time.sleep(0.2)
                return f"Focused window '{best['title']}' on Tela {best['monitor_index']}"
            # Fallback to WScript.Shell AppActivate
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title_q}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5, **_WIN_HIDE,
            )
            time.sleep(0.25)
            return f"Focused window: {title_q}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"

def _close_app(app_name: str, confirmed_index: int | None = None) -> str:
    """Close the application the user named — that one, and never this one.

    THE BUG THIS REPLACES
        `computer_settings.close_app` was two lines:

            if _OS == "Darwin": pyautogui.hotkey("command", "q")
            else:               pyautogui.hotkey("alt", "f4")

        No target. It sent Alt+F4 to whatever window had focus, and while
        somebody is talking to the assistant the window with focus is very
        often the assistant — which is why people reported that asking it to
        close an app closed JARVIS itself. It also returned nothing at all, so
        the model announced a success it had no information about.

        The keystroke is not fixable by aiming it better. "The focused window"
        is the wrong idea: the user named an application, so the application is
        what should be found and asked to close.

    HOW THIS ONE BEHAVES
        * The name is matched against what is actually RUNNING — no list of
          applications, so anything on any machine in any country works.
        * The assistant's own process tree is never a candidate. When the only
          thing matching is the assistant, that is said out loud rather than
          obeyed.
        * Two equally good matches is a question, not a coin toss. Closing the
          wrong window loses somebody's unsaved work.
        * It asks politely — WM_CLOSE on Windows, SIGTERM elsewhere — so an
          application with unsaved changes gets to say so, and it NEVER
          escalates to a kill.
        * It then checks whether the process is gone, and answers `done` only
          if it is.
    """
    app_name = (app_name or "").strip()
    if not app_name:
        return outcome.failed("close_app", "no application name was given")

    if not appidentity._PSUTIL:
        return outcome.failed(
            "close_app",
            "psutil is not installed, so running applications cannot be found "
            "- run: pip install psutil",
            app=app_name,
        )

    matches = appidentity.running(app_name)

    if not matches:
        # Nothing, or nothing that is not us. Telling those two apart matters:
        # "it is not running" and "the only thing by that name is me" need
        # completely different sentences.
        including_self = appidentity.running(app_name, include_self=True)
        if any(m.is_self for m in including_self):
            return outcome.failed(
                "close_app",
                "the only thing matching that name is the assistant itself, "
                "and it will not close itself - if the user really wants the "
                "assistant closed they should close its window themselves",
                app=app_name,
            )
        return outcome.failed(
            "close_app",
            "no running application matches that name - it may already be "
            "closed, or be running under a different name",
            app=app_name,
        )

    # Group by process NAME, because twenty `opera.exe` are one application
    # with nineteen helpers, not twenty applications — and closing "Opera"
    # means all of them. `matches` is already best-first, so insertion order
    # here ranks the groups.
    by_name: dict[str, list] = {}
    for match in matches:
        by_name.setdefault(match.label, []).append(match)

    ranked = list(by_name.items())          # [(name, [matches...]), ...]
    target_name, group = ranked[0]

    # Two DIFFERENT applications that answer equally well is a question, not a
    # coin toss. Only when they tie: "discord" beating "discordcanary" on an
    # exact match is a clear winner and interrupting the user to confirm it
    # would be the assistant refusing to do an unambiguous thing.
    if len(ranked) > 1 and not confirmed_index:
        best_score = group[0].score
        tied = [name for name, ms in ranked if ms[0].score == best_score]
        if len(tied) > 1:
            return outcome.ask(
                "close_app",
                f"more than one application matches '{app_name}' equally well: "
                f"{', '.join(tied[:4])} - which one should be closed?",
                app=app_name, candidates=len(tied),
            )
        print(f"[ComputerControl] close_app: '{app_name}' -> {target_name} "
              f"(also matched: {', '.join(n for n, _ in ranked[1:5])})")

    closed, still_open, reason = 0, 0, ""
    for match in group:
        gone, detail = appidentity.request_close(match)
        if gone:
            closed += 1
        else:
            still_open += 1
            reason = reason or detail

    if closed and not still_open:
        return outcome.done(
            "close_app", app=app_name, closed=target_name,
            processes=closed, verified=True,
        )

    if closed and still_open:
        # Partly gone. Common and benign for multi-process applications: the
        # window is shut and a background helper is taking its time. Said as
        # `unverified` because that is exactly what it is.
        return outcome.unverified(
            "close_app",
            f"{closed} of {closed + still_open} processes closed; the rest are "
            f"still running - {reason}",
            app=app_name, closed=target_name,
        )

    return outcome.failed(
        "close_app", reason or "the application did not close",
        app=app_name, matched=target_name,
    )


def _extract_json_block(text: str) -> dict | None:
    """Parse a JSON object from Gemini output even when wrapped in markdown fences."""
    raw = (text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _box_2d_to_virtual_center(box_2d: list, mon: dict) -> tuple[int, int] | None:
    """Convert Gemini normalized [ymin, xmin, ymax, xmax] (0..1000) into virtual desktop (x, y)."""
    if not isinstance(box_2d, (list, tuple)) or len(box_2d) != 4:
        return None
    try:
        ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
    except (TypeError, ValueError):
        return None
    ymin = max(0.0, min(1000.0, ymin))
    xmin = max(0.0, min(1000.0, xmin))
    ymax = max(0.0, min(1000.0, ymax))
    xmax = max(0.0, min(1000.0, xmax))
    if xmax < xmin:
        xmin, xmax = xmax, xmin
    if ymax < ymin:
        ymin, ymax = ymax, ymin
    cx = int(mon["left"]) + int(round(((xmin + xmax) / 2000.0) * int(mon["width"])))
    cy = int(mon["top"]) + int(round(((ymin + ymax) / 2000.0) * int(mon["height"])))
    cx = max(int(mon["left"]), min(int(mon["left"]) + int(mon["width"]) - 1, cx))
    cy = max(int(mon["top"]), min(int(mon["top"]) + int(mon["height"]) - 1, cy))
    return cx, cy


def _uia_find(description: str, monitor: int | str | None = None, budget_sec: float = 1.0) -> dict | None:
    """
    Layer 1 (Windows UI Automation): instant pixel-exact bounding box lookup on
    native UI controls (buttons, tabs, links, edit fields, menus) in the active window.
    Returns None when ambiguous or unavailable so Layer 2 (Vision) takes over seamlessly.
    """
    if platform.system() != "Windows":
        return None
    query = appidentity.fold(description)
    if len(query) < 2:
        return None
    # Skip UIA when the description clearly refers to visual geometry/icons rather than control labels
    visual_hints = ("icone", "icon", "cor", "azul", "vermelho", "verde", "roxo", "logo", "imagem", "foto", "canto", "topo", "baixo")
    if any(h in query for h in visual_hints):
        return None

    try:
        import ctypes
        from pywinauto import Desktop
        from actions.screen_processor import ensure_dpi_awareness, list_screens, monitor_for_point, _select_monitors

        ensure_dpi_awareness()
        fg = ctypes.windll.user32.GetForegroundWindow()
        if not fg:
            return None

        mons = list_screens()
        allowed_mons = {m["index"] for m in _select_monitors(mons, monitor)} if monitor else {m["index"] for m in mons}

        deadline = time.monotonic() + budget_sec
        win = Desktop(backend="uia").window(handle=fg)
        interactive_types = {
            "Button", "Edit", "Hyperlink", "MenuItem", "TabItem",
            "CheckBox", "RadioButton", "ComboBox", "ListItem", "TreeItem", "SplitButton",
        }
        best: dict | None = None
        best_score = 0

        for ctrl in win.descendants():
            if time.monotonic() > deadline:
                break
            try:
                ctype = ctrl.element_info.control_type or ""
                if ctype not in interactive_types:
                    continue
                name = (ctrl.element_info.name or "").strip()
                if not name:
                    continue
                folded = appidentity.fold(name)
                if not folded:
                    continue
                if folded == query:
                    score = 100
                elif len(query) >= 4 and (folded.startswith(query) or query == folded):
                    score = 80
                elif len(query) >= 5 and query in folded and len(folded) <= len(query) * 2 + 8:
                    score = 65
                else:
                    continue

                rect = ctrl.rectangle()
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w < 6 or h < 6 or w > 2000 or h > 1000:
                    continue
                cx = int((rect.left + rect.right) // 2)
                cy = int((rect.top + rect.bottom) // 2)
                mon = monitor_for_point(cx, cy, mons)
                if mon and mon["index"] not in allowed_mons:
                    continue
                if score > best_score:
                    best_score = score
                    best = {
                        "x": cx,
                        "y": cy,
                        "monitor": mon["index"] if mon else 1,
                        "label": f"{name} ({ctype})",
                        "source": "uia",
                    }
                    if score >= 100:
                        break
            except Exception:
                continue
        return best
    except Exception:
        return None


def _vision_find(description: str, monitor: int | str | None = None) -> dict | None:
    """
    Layer 2 (Per-Monitor High-Res Gemini SMART Vision Grounding):
    Captures each physical monitor separately at high resolution and uses Gemini's
    native normalized [ymin, xmin, ymax, xmax] (0..1000) bounding box grounding.
    """
    if not _get_api_key():
        print("[ComputerControl] ⚠️ No API key for vision_find")
        return None

    try:
        from google.genai import types as gtypes
        from actions.screen_processor import _capture_screens_with_meta, get_screen_context
        from core import gemini

        frames = _capture_screens_with_meta(monitor=monitor)
        if not frames:
            return None

        ctx = get_screen_context()
        parts: list = []
        mon_by_index: dict[int, dict] = {}
        for f in frames:
            mon_by_index[int(f["index"])] = f
            parts.append(f"=== MONITOR {f['index']}: {f['label']} ===")
            parts.append(gtypes.Part.from_bytes(data=f["bytes"], mime_type=f["mime_type"]))

        prompt = (
            f"{ctx}\n\n"
            f"TASK: Locate the EXACT clickable UI element described as: \"{description}\".\n"
            f"You were shown {len(frames)} separate monitor image(s) above, each labeled with its MONITOR number.\n"
            f"Return ONLY valid JSON (no markdown, no explanation) with this exact schema:\n"
            f"{{\"found\": true, \"monitor\": <monitor_number>, \"box_2d\": [ymin, xmin, ymax, xmax], \"label\": \"short element label\"}}\n"
            f"Rules:\n"
            f"- `box_2d` MUST be normalized 0 to 1000 relative to THAT specific monitor image (`ymin, xmin, ymax, xmax`, where 0 is top/left and 1000 is bottom/right).\n"
            f"- Make `box_2d` tight around the clickable target (button, icon, input field, link, tab).\n"
            f"- If the element is NOT visible on any shown monitor, return: {{\"found\": false}}"
        )
        parts.append(prompt)

        response = gemini.call(parts, tier=gemini.SMART, timeout_ms=25_000)
        if response is None:
            return None

        data = _extract_json_block(response.text or "")
        if not data or not data.get("found"):
            return None

        mon_idx = int(data.get("monitor") or frames[0]["index"])
        mon = mon_by_index.get(mon_idx) or frames[0]
        coords = _box_2d_to_virtual_center(data.get("box_2d"), mon)
        if not coords:
            return None

        return {
            "x": coords[0],
            "y": coords[1],
            "monitor": mon["index"],
            "label": str(data.get("label") or description),
            "source": "vision",
        }
    except Exception as e:
        print(f"[ComputerControl] ⚠️ vision_find failed: {e}")
        return None


def _screen_find_info(description: str, monitor: int | str | None = None, prefer_uia: bool = True) -> dict | None:
    """Hybrid locator: tries instant pixel-exact Windows UIA first, then per-monitor Gemini Vision."""
    desc = (description or "").strip()
    if not desc:
        return None
    if prefer_uia:
        uia = _uia_find(desc, monitor=monitor)
        if uia:
            print(f"[ComputerControl] 🎯 UIA hit '{desc}' → ({uia['x']}, {uia['y']}) Tela {uia['monitor']}")
            return uia
    vis = _vision_find(desc, monitor=monitor)
    if vis:
        print(f"[ComputerControl] 🎯 Vision hit '{desc}' → ({vis['x']}, {vis['y']}) Tela {vis['monitor']} [{vis['label']}]")
        return vis
    return None


def _screen_find(description: str, monitor: int | str | None = None) -> tuple[int, int] | None:
    info = _screen_find_info(description, monitor=monitor)
    return (info["x"], info["y"]) if info else None


def _list_windows() -> str:
    from actions.screen_processor import get_screen_context
    ctx = get_screen_context()
    return ctx or "Could not enumerate visible windows."


def _move_window(title: str = "", monitor: int | str = "primary", maximize: bool = False) -> str:
    """Move a visible window (by partial title, or active window if empty) to the requested monitor."""
    if platform.system() != "Windows":
        return "move_window is currently supported on Windows."
    try:
        import ctypes
        from actions.screen_processor import ensure_dpi_awareness, list_screens, list_visible_windows, _select_monitors

        ensure_dpi_awareness()
        mons = list_screens()
        targets = _select_monitors(mons, monitor)
        if not targets:
            return f"Monitor '{monitor}' not found."
        target_mon = targets[0]

        wins = list_visible_windows(mons)
        win = None
        q = appidentity.fold(title)
        if q:
            for w in wins:
                if q in appidentity.fold(w["title"]):
                    win = w
                    break
        else:
            win = next((w for w in wins if w["is_active"]), None)
        if not win:
            return f"Window not found: '{title or 'active window'}'"

        user32 = ctypes.windll.user32
        hwnd = win["hwnd"]
        SW_RESTORE = 9
        SW_MAXIMIZE = 3
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.08)

        w = min(win["width"], max(400, target_mon["width"] - 40))
        h = min(win["height"], max(300, target_mon["height"] - 60))
        new_x = target_mon["left"] + max(0, (target_mon["width"] - w) // 2)
        new_y = target_mon["top"] + max(0, (target_mon["height"] - h) // 2)
        user32.MoveWindow(hwnd, int(new_x), int(new_y), int(w), int(h), True)
        if maximize:
            time.sleep(0.06)
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
        user32.SetForegroundWindow(hwnd)
        return f"Moved '{win['title']}' to {target_mon['label']}" + (" (maximized)" if maximize else "")
    except Exception as e:
        return f"move_window failed: {e}"


def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for DPI-aware multi-monitor computer control actions.
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
                press_enter=bool(params.get("press_enter", False)),
            )

        if action in ("click", "left_click"):
            return _click(params.get("x"), params.get("y"), "left", 1)

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2)

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
                x=params.get("x"),
                y=params.get("y"),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "get_cursor":
            from actions.screen_processor import get_cursor_info
            c = get_cursor_info()
            return f"Cursor at ({c['x']}, {c['y']}) on {c['monitor_label']}"

        if action == "list_windows":
            return _list_windows()

        if action == "move_window":
            return _move_window(
                title=params.get("title", ""),
                monitor=params.get("monitor", "primary"),
                maximize=bool(params.get("maximize", False)),
            )

        if action == "screen_find":
            info = _screen_find_info(params.get("description", ""), monitor=params.get("monitor"))
            if info:
                return f"{info['x']},{info['y']} (Tela {info['monitor']} via {info['source']}: {info['label']})"
            return "NOT_FOUND"

        if action in ("screen_click", "screen_double_click", "screen_right_click", "screen_hover"):
            desc = params.get("description", "")
            info = _screen_find_info(desc, monitor=params.get("monitor"))
            if not info:
                return f"Element not found on screen: '{desc}'"
            if action == "screen_hover":
                _move(info["x"], info["y"])
                return f"Hovered '{info['label']}' at ({info['x']}, {info['y']}) on Tela {info['monitor']} [{info['source']}]"
            btn = "right" if action == "screen_right_click" else str(params.get("button") or "left")
            clicks = 2 if action == "screen_double_click" else int(params.get("clicks") or 1)
            _click(x=info["x"], y=info["y"], button=btn, clicks=clicks)
            return f"Clicked '{info['label']}' at ({info['x']}, {info['y']}) on Tela {info['monitor']} [{info['source']}, {btn} x{clicks}]"

        if action == "screen_type":
            desc = params.get("description", "")
            text = params.get("text", "")
            info = _screen_find_info(desc, monitor=params.get("monitor"))
            if not info:
                return f"Input field not found on screen: '{desc}'"
            _click(x=info["x"], y=info["y"], button="left", clicks=1)
            time.sleep(0.18)
            typed = _smart_type(
                text,
                clear_first=bool(params.get("clear_first", False)),
                press_enter=bool(params.get("press_enter", False)),
            )
            return f"Focused '{info['label']}' on Tela {info['monitor']} and {typed}"

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action in ("close_app", "close_application", "quit_app"):
            return _close_app(
                params.get("app_name") or params.get("text") or "",
                confirmed_index=params.get("confirmed"),
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": (
        "Precision DPI-aware multi-monitor computer control across ALL screens: "
        "click/double-click/right-click/hover elements by visual description (hybrid Windows UIA + per-monitor Gemini Vision grounding), "
        "type Unicode/Portuguese text into fields (`screen_type`, `type`, `smart_type`), hotkeys, scroll, move mouse, "
        "list/focus/move windows between monitors (`list_windows`, `focus_window`, `move_window`), check cursor (`get_cursor`), "
        "take full multi-monitor screenshots, and CLOSE an application (`close_app`). "
        "For complex multi-step GUI workflows requiring repeated screen observation and decisions, prefer `autonomous_task`. "
        "Always name the application in 'app_name' for `close_app`. To OPEN an application use `open_app`."
    ),
    "brief": (
        "Multi-monitor mouse/keyboard/window control: screen_click, screen_type, move_window, list_windows, focus_window, type, hotkeys, scroll, screenshot, and close_app."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "screen_click | screen_double_click | screen_right_click | screen_hover | screen_type | screen_find | "
                    "type | smart_type | click | double_click | right_click | move | drag | hotkey | press | scroll | "
                    "copy | paste | screenshot | wait | clear_field | get_cursor | list_windows | focus_window | move_window | "
                    "close_app | random_data | user_data"
                )
            },
            "app_name": {
                "type": "STRING",
                "description": "For close_app: the application to close, named as the user said it. Never leave empty."
            },
            "confirmed": {
                "type": "BOOLEAN",
                "description": "For close_app: set true only after user clarified an ambiguous match."
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste (supports full Portuguese accents/Unicode)"
            },
            "x": {
                "type": "INTEGER",
                "description": "Virtual desktop X coordinate (may be negative on left monitor)"
            },
            "y": {
                "type": "INTEGER",
                "description": "Virtual desktop Y coordinate"
            },
            "x1": {"type": "INTEGER", "description": "Drag start X"},
            "y1": {"type": "INTEGER", "description": "Drag start Y"},
            "x2": {"type": "INTEGER", "description": "Drag end X"},
            "y2": {"type": "INTEGER", "description": "Drag end Y"},
            "button": {
                "type": "STRING",
                "description": "Mouse button: left | right | middle"
            },
            "clicks": {
                "type": "INTEGER",
                "description": "Number of clicks (1 or 2)"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination e.g. 'ctrl+c', 'alt+tab', 'win+d'"
            },
            "key": {
                "type": "STRING",
                "description": "Single key e.g. 'enter', 'esc', 'tab'"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait"
            },
            "title": {
                "type": "STRING",
                "description": "Window title fragment for focus_window / move_window"
            },
            "monitor": {
                "type": "STRING",
                "description": "Optional target monitor: 'all', '1', '2', '3', 'primary', 'left', 'center', or 'right'"
            },
            "maximize": {
                "type": "BOOLEAN",
                "description": "For move_window: maximize window after moving to target monitor"
            },
            "description": {
                "type": "STRING",
                "description": "Natural-language description of the UI element to find/click/type into"
            },
            "press_enter": {
                "type": "BOOLEAN",
                "description": "For screen_type / smart_type: press Enter after typing (default: false)"
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true for smart_type, false for screen_type)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}
