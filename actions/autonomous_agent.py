"""
Autonomous Multi-Monitor Visual Desktop Agent for FRIDAY (`autonomous_task`).

Runs an Observe -> Reason -> Act -> Verify loop using `gemini.SMART` across all
connected monitors plus real-time OS window/cursor metadata. Designed for complex
multi-step desktop workflows that require seeing the screen, deciding the next
step, acting precisely (DPI-aware multi-monitor mouse, Unicode keyboard, window
management, launching apps/URLs), and verifying the result before moving on.
"""
from __future__ import annotations

import json
import time
import webbrowser
from typing import Any

from core import gemini, outcome
from actions.computer_control import (
    _box_2d_to_virtual_center,
    _click,
    _drag,
    _extract_json_block,
    _focus_window,
    _hotkey,
    _move,
    _move_window,
    _press,
    _scroll,
    _smart_type,
    _type,
)
from actions.screen_processor import _capture_screens_with_meta, get_screen_context


_SYSTEM_GUIDE = """You are FRIDAY's Autonomous Desktop Execution Brain running on a multi-monitor Windows PC.
At every step you receive:
1. Real-time OS context (cursor coordinates, focused window, and visible windows per monitor).
2. Crisp per-monitor screenshots labeled `MONITOR 1`, `MONITOR 2`, `MONITOR 3`, etc.
3. The user's goal and the history of actions already executed.

Return ONLY valid JSON (no markdown fences, no commentary outside JSON) with this exact schema:
{
  "thought": "brief reasoning about what changed on screen and the exact next step",
  "action": "click | double_click | right_click | hover | click_and_type | type | hotkey | press | scroll | drag | focus_window | move_window | open_app | open_url | wait | done | ask_user",
  "monitor": 2,
  "box_2d": [ymin, xmin, ymax, xmax],
  "box_2d_end": [ymin, xmin, ymax, xmax],
  "text": "",
  "clear_first": false,
  "press_enter": false,
  "keys": "",
  "key": "",
  "direction": "down",
  "amount": 4,
  "title": "",
  "maximize": false,
  "app_name": "",
  "url": "",
  "seconds": 1.0,
  "summary": ""
}

CRITICAL RULES:
- `box_2d` MUST be normalized 0..1000 `[ymin, xmin, ymax, xmax]` relative to the chosen `monitor` image.
- Only include fields relevant to the chosen `action`.
- Prefer `click_and_type` (with `monitor`, `box_2d`, `text`, `clear_first`, `press_enter`) when filling a search bar or input field.
- Prefer `focus_window`, `move_window`, `open_app`, `open_url`, or `hotkey` whenever faster/more reliable than clicking through menus.
- Verify the previous step actually succeeded on screen before declaring `"action": "done"`.
- If a step failed (e.g. click missed or menu didn't open), adjust and try an alternative approach instead of repeating the exact same coordinates.
- SAFETY: NEVER submit payments, delete permanent files, send external messages/emails, or enter passwords on your own — return `"action": "ask_user"` with a clear Portuguese `summary` asking the user to confirm or take over.
- When the goal is complete, return `"action": "done"` with a concise Portuguese `summary` of what was accomplished.
"""


def _execute_step(step: dict[str, Any], mon_by_index: dict[int, dict]) -> str:
    action = str(step.get("action") or "").strip().lower()
    mon_idx = step.get("monitor")
    mon = mon_by_index.get(int(mon_idx)) if mon_idx is not None and str(mon_idx).isdigit() else None
    if mon is None and mon_by_index:
        mon = next(iter(mon_by_index.values()))

    def _coords(key: str = "box_2d") -> tuple[int, int] | None:
        if mon is None:
            return None
        return _box_2d_to_virtual_center(step.get(key), mon)

    if action in ("click", "double_click", "right_click", "hover"):
        pt = _coords("box_2d")
        if not pt:
            return f"failed: missing/invalid box_2d for {action}"
        if action == "hover":
            return _move(pt[0], pt[1])
        btn = "right" if action == "right_click" else "left"
        clicks = 2 if action == "double_click" else 1
        return _click(pt[0], pt[1], button=btn, clicks=clicks) + f" [Tela {mon['index']}]"

    if action == "click_and_type":
        pt = _coords("box_2d")
        if not pt:
            return "failed: missing/invalid box_2d for click_and_type"
        _click(pt[0], pt[1], button="left", clicks=1)
        time.sleep(0.18)
        typed = _smart_type(
            str(step.get("text") or ""),
            clear_first=bool(step.get("clear_first", False)),
            press_enter=bool(step.get("press_enter", False)),
        )
        return f"Clicked ({pt[0]}, {pt[1]}) [Tela {mon['index']}] & {typed}"

    if action == "type":
        text = str(step.get("text") or "")
        if step.get("clear_first") or step.get("press_enter"):
            return _smart_type(
                text,
                clear_first=bool(step.get("clear_first", False)),
                press_enter=bool(step.get("press_enter", False)),
            )
        return _type(text)

    if action == "hotkey":
        raw = step.get("keys") or ""
        keys = [k.strip() for k in raw.split("+") if k.strip()] if isinstance(raw, str) else list(raw)
        if not keys:
            return "failed: empty hotkey"
        return _hotkey(*keys)

    if action == "press":
        return _press(str(step.get("key") or "enter"))

    if action == "scroll":
        pt = _coords("box_2d") if step.get("box_2d") else None
        return _scroll(
            direction=str(step.get("direction") or "down"),
            amount=int(step.get("amount") or 4),
            x=pt[0] if pt else None,
            y=pt[1] if pt else None,
        )

    if action == "drag":
        p1 = _coords("box_2d")
        p2 = _coords("box_2d_end")
        if not (p1 and p2):
            return "failed: drag requires box_2d and box_2d_end"
        return _drag(p1[0], p1[1], p2[0], p2[1])

    if action == "focus_window":
        return _focus_window(str(step.get("title") or ""))

    if action == "move_window":
        return _move_window(
            title=str(step.get("title") or ""),
            monitor=step.get("monitor") or "primary",
            maximize=bool(step.get("maximize", False)),
        )

    if action == "open_app":
        from actions.open_app import open_app
        app_name = str(step.get("app_name") or step.get("text") or "").strip()
        return str(open_app({"app_name": app_name}))

    if action == "open_url":
        url = str(step.get("url") or step.get("text") or "").strip()
        if not url:
            return "failed: empty url"
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url)
        time.sleep(1.0)
        return f"Opened URL: {url}"

    if action == "wait":
        secs = max(0.2, min(10.0, float(step.get("seconds") or 1.0)))
        time.sleep(secs)
        return f"Waited {secs:.1f}s"

    return f"unsupported action '{action}'"


def autonomous_task(
    parameters: dict,
    player: Any = None,
    speak: Any = None,
    session_memory: Any = None,
) -> str:
    """
    Execute a multi-step desktop goal autonomously using an Observe -> Reason -> Act -> Verify loop.
    """
    params = parameters or {}
    goal = str(params.get("goal") or params.get("task") or "").strip()
    if not goal:
        return outcome.failed("autonomous_task", "Nenhum objetivo foi informado para a tarefa autônoma.")

    monitor_scope = params.get("monitor") or "all"
    max_steps = max(1, min(12, int(params.get("max_steps") or 8)))

    try:
        from google.genai import types as gtypes
    except Exception as exc:
        return outcome.failed("autonomous_task", f"SDK Gemini indisponível: {exc}")

    history: list[str] = []
    if player and hasattr(player, "write_log"):
        player.write_log(f"SYS: Agente autônomo iniciado — {goal[:90]}")

    for step_num in range(1, max_steps + 1):
        try:
            frames = _capture_screens_with_meta(monitor=monitor_scope, max_edge=1280, quality=84)
        except Exception as exc:
            return outcome.failed("autonomous_task", f"Falha ao capturar telas no passo {step_num}: {exc}")

        if not frames:
            return outcome.failed("autonomous_task", "Nenhuma tela disponível para captura.")

        ctx = get_screen_context()
        mon_by_index = {int(f["index"]): f for f in frames}

        parts: list = [_SYSTEM_GUIDE]
        for f in frames:
            parts.append(f"=== MONITOR {f['index']}: {f['label']} ===")
            parts.append(gtypes.Part.from_bytes(data=f["bytes"], mime_type=f["mime_type"]))

        hist_block = "\n".join(history[-8:]) if history else "(nenhum passo executado ainda)"
        parts.append(
            f"{ctx}\n\n"
            f"USER GOAL: {goal}\n"
            f"STEP: {step_num} of {max_steps}\n"
            f"HISTORY:\n{hist_block}\n\n"
            f"Decide the single best next action in JSON."
        )

        resp = gemini.call(parts, tier=gemini.SMART, timeout_ms=30_000)
        if resp is None or not (resp.text or "").strip():
            return outcome.failed(
                "autonomous_task",
                f"O modelo de visão não respondeu no passo {step_num}.",
                steps_completed=len(history),
            )

        plan = _extract_json_block(resp.text or "")
        if not plan:
            history.append(f"Step {step_num}: invalid JSON response from planner")
            continue

        act = str(plan.get("action") or "").strip().lower()
        thought = str(plan.get("thought") or "").strip()
        summary = str(plan.get("summary") or thought).strip()
        print(f"[AutoAgent] Step {step_num}/{max_steps} → {act} | {thought[:100]}")

        if act == "done":
            return outcome.done(
                "autonomous_task",
                summary=summary or "Tarefa concluída com sucesso.",
                steps=step_num - 1,
            )

        if act == "ask_user":
            return outcome.ask(
                "autonomous_task",
                summary or "Preciso da sua confirmação antes de continuar esta etapa.",
                steps=step_num - 1,
            )

        try:
            exec_res = _execute_step(plan, mon_by_index)
        except Exception as exc:
            exec_res = f"error: {exc}"

        entry = f"Step {step_num}: {act} ({thought[:70]}) -> {exec_res}"
        history.append(entry)
        print(f"[AutoAgent]   ↳ {exec_res}")
        # Brief settle pause so UI renders before the next observation
        time.sleep(0.55)

    return outcome.unverified(
        "autonomous_task",
        f"Atingi o limite de {max_steps} passos para '{goal}'. Última ação: {history[-1] if history else 'nenhuma'}.",
        steps=max_steps,
    )


TOOL = {
    "name": "autonomous_task",
    "description": (
        "Autonomous multi-monitor visual desktop agent (Observe -> Reason -> Act -> Verify). "
        "Use this whenever the user gives a multi-step goal on the computer that spans apps, "
        "windows, or monitors — e.g. organizing windows across the 3 screens, navigating a desktop app, "
        "filling forms, clicking through menus, opening a site and performing multiple visual steps, "
        "or troubleshooting something on screen. "
        "Prefer native API plugins (Gmail, Calendar, Drive, Docs, Sheets, Tasks, Contacts, YouTube, Alexa) "
        "whenever a direct API tool exists; use `autonomous_task` for visual desktop/UI workflows."
    ),
    "brief": (
        "Autonomous multi-step visual agent across all 3 screens: observes, clicks, types, manages windows, and verifies until the desktop goal is done."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "goal": {
                "type": "STRING",
                "description": "Clear description of the end-to-end goal to accomplish on the computer.",
            },
            "monitor": {
                "type": "STRING",
                "description": "Optional monitor focus: 'all' (default), '1', '2', '3', 'primary', 'left', 'center', or 'right'.",
            },
            "max_steps": {
                "type": "INTEGER",
                "description": "Maximum visual reasoning steps (1..12, default 8).",
            },
        },
        "required": ["goal"],
    },
    "handler": autonomous_task,
}
