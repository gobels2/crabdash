"""Claude Code's status line: saves the usage limits for crabdash.py and prints one short line.

Claude Code starts this after each answer, with a JSON text on stdin. It must never disturb Claude Code:
an error gives no output and exit code 0. Fields: https://code.claude.com/docs/en/statusline
"""
import json
import os
import re
import sys
import time

WINDOWS = ("five_hour", "seven_day")


def save(session, api, windows):
    folder = os.path.join(os.environ["LOCALAPPDATA"], "crabdash", "sessions")
    path = os.path.join(folder, session + ".json")
    try:
        with open(path, encoding="utf-8") as file:
            if api != [None, None] and json.load(file)["api"] == api:
                return  # an old session that runs its status line again: no new answer, so no new numbers
    except (OSError, ValueError, KeyError, TypeError):
        pass
    os.makedirs(folder, exist_ok=True)
    temp = os.path.join(folder, session + ".tmp")
    with open(temp, "w", encoding="utf-8") as file:
        json.dump({"ts": time.time(), "api": api, **windows}, file)
    for attempt in range(5):
        try:
            return os.replace(temp, path)
        except PermissionError:  # crabdash.py reads the old file at this moment
            time.sleep(0.02)


def main():
    data = json.loads(sys.stdin.buffer.read())
    cost = data.get("cost") or {}
    limits = data.get("rate_limits") or {}
    api = [cost.get("total_api_duration_ms"), cost.get("total_cost_usd")]
    windows = {}
    for name in WINDOWS:
        window = limits.get(name) or {}
        if window.get("used_percentage") is not None and window.get("resets_at") is not None:
            windows[name] = {"used": window["used_percentage"], "resets_at": window["resets_at"]}

    # Both values at 0: the session started and has no answer yet.
    answered = api == [None, None] or any(api)
    # No windows: a resumed session before its next answer. Its last saved numbers are still the best ones.
    if answered and windows and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(data.get("session_id"))):
        save(data["session_id"], api, windows)

    parts = [f"{label} {round(windows[name]['used'])}%"
             for label, name in zip(("5h", "week"), WINDOWS) if name in windows]
    context = (data.get("context_window") or {}).get("used_percentage")
    if context is not None:
        parts.append(f"context {round(context)}%")
    if parts:
        os.write(1, (" · ".join(parts) + "\n").encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
