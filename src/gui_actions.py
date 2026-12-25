"""Optional human-in-the-loop GUI actions wrapper using PyAutoGUI (Phase 2).

PyAutoGUI is intentionally NOT a required dependency in requirements.txt so the
cloud web app and Docker image stay lightweight. When installed locally, every
GUI action requires explicit `approved=True`, enforces `FAILSAFE=True` (move
mouse to top-left corner to abort), and logs redacted audit entries.
"""

from __future__ import annotations

from typing import Any

from src.desktop_agent import log_desktop_action


def _load_pyautogui() -> tuple[Any | None, str | None]:
    try:
        import pyautogui  # type: ignore[import-not-found]

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.25
        return pyautogui, None
    except ImportError:
        return (
            None,
            "PyAutoGUI is not installed. Run `pip install pyautogui` locally only if you want GUI automation.",
        )


def get_gui_status() -> dict[str, Any]:
    """Report whether optional GUI automation is installed and screen bounds."""
    pag, err = _load_pyautogui()
    if pag is None:
        return {"available": False, "screen_size": None, "failsafe": True, "error": err}
    size = pag.size()
    return {
        "available": True,
        "screen_size": (int(size.width), int(size.height)),
        "failsafe": bool(getattr(pag, "FAILSAFE", True)),
        "error": None,
    }


def _validate_coordinates(x: int, y: int, width: int, height: int) -> tuple[bool, str | None]:
    if not (0 <= x < width and 0 <= y < height):
        return False, f"Coordinates ({x}, {y}) are outside screen bounds ({width}x{height})."
    return True, None


def preview_gui_action(action: str, **params: Any) -> dict[str, Any]:
    """Return a structured dry-run preview of a GUI action without executing it."""
    supported = {"move", "click", "type", "hotkey"}
    act = (action or "").strip().lower()
    if act not in supported:
        return {
            "ok": False,
            "action": act,
            "params": params,
            "summary": "",
            "error": f"Unsupported GUI action '{action}'. Allowed: {', '.join(sorted(supported))}.",
        }
    if act in {"move", "click"}:
        x = params.get("x")
        y = params.get("y")
        if not isinstance(x, int) or not isinstance(y, int):
            return {"ok": False, "action": act, "params": params, "summary": "", "error": "Integer x and y required."}
        return {"ok": True, "action": act, "params": {"x": x, "y": y}, "summary": f"{act.title()} at ({x}, {y})", "error": None}
    if act == "type":
        text = str(params.get("text", ""))
        if not text:
            return {"ok": False, "action": act, "params": params, "summary": "", "error": "Non-empty text required."}
        if len(text) > 500:
            return {"ok": False, "action": act, "params": params, "summary": "", "error": "Text exceeds 500-character limit."}
        return {"ok": True, "action": act, "params": {"length": len(text)}, "summary": f"Type {len(text)} character(s)", "error": None}
    keys = params.get("keys") or []
    if not isinstance(keys, (list, tuple)) or not keys or not all(isinstance(k, str) and k.strip() for k in keys):
        return {"ok": False, "action": act, "params": params, "summary": "", "error": "Non-empty list of key names required."}
    clean_keys = [k.strip().lower() for k in keys]
    return {"ok": True, "action": act, "params": {"keys": clean_keys}, "summary": f"Press hotkey {'+'.join(clean_keys)}", "error": None}


def execute_gui_action(
    action: str,
    approved: bool = False,
    **params: Any,
) -> dict[str, Any]:
    """Execute a GUI action ONLY after preview validation, installation check, and approval."""
    prev = preview_gui_action(action, **params)
    if not prev["ok"]:
        return {"ok": False, "action": action, "summary": "", "error": prev["error"]}

    if not approved:
        log_desktop_action("gui_denied", {"action": prev["action"], "reason": "not_approved"})
        return {
            "ok": False,
            "action": prev["action"],
            "summary": prev["summary"],
            "error": "GUI action cancelled: explicit user approval (approved=True) is required.",
        }

    pag, err = _load_pyautogui()
    if pag is None:
        return {"ok": False, "action": prev["action"], "summary": prev["summary"], "error": err}

    try:
        act = prev["action"]
        if act in {"move", "click"}:
            size = pag.size()
            ok, bounds_err = _validate_coordinates(params["x"], params["y"], int(size.width), int(size.height))
            if not ok:
                return {"ok": False, "action": act, "summary": prev["summary"], "error": bounds_err}
            if act == "move":
                pag.moveTo(params["x"], params["y"], duration=0.2)
            else:
                pag.click(params["x"], params["y"])
        elif act == "type":
            pag.write(str(params["text"]), interval=0.02)
        elif act == "hotkey":
            pag.hotkey(*prev["params"]["keys"])

        log_desktop_action("gui_action", {"action": act, "params": prev["params"]})
        return {"ok": True, "action": act, "summary": prev["summary"], "error": None}
    except Exception as exc:
        log_desktop_action("gui_error", {"action": prev["action"], "error": str(exc)})
        return {"ok": False, "action": prev["action"], "summary": prev["summary"], "error": str(exc)}
