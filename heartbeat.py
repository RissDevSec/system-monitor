"""Heartbeat and notification-health files used by the Docker healthcheck.

The monitor touches the heartbeat file after every successful check and writes
the notification status next to it. Running this file (python heartbeat.py)
exits 0 only when the monitor is alive and alert delivery is not stuck.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HEARTBEAT_FILE = Path("/tmp/monitor.heartbeat")
STATUS_FILE = Path("/tmp/monitor.status.json")


def beat() -> None:
    HEARTBEAT_FILE.touch()


def write_status(*, notification_ok: bool, pending_alerts: bool) -> None:
    payload = {
        "updated_at": time.time(),
        "notification_ok": notification_ok,
        "pending_alerts": pending_alerts,
    }

    temporary = STATUS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(STATUS_FILE)


def _max_age_seconds() -> int | None:
    try:
        interval = int(os.getenv("CHECK_INTERVAL", "60"))
    except ValueError:
        return None

    if interval < 1:
        return None

    # Allow a few slow or failed cycles (CPU sample, Telegram timeout) before
    # reporting unhealthy.
    return interval * 3 + 10


def is_alive() -> bool:
    max_age = _max_age_seconds()
    if max_age is None:
        return False

    try:
        age = time.time() - HEARTBEAT_FILE.stat().st_mtime
    except OSError:
        return False

    return age < max_age


def notification_ok() -> bool:
    try:
        payload = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Before the first check there is no status yet. Liveness still covers
        # startup failures through the heartbeat file.
        return True

    if not isinstance(payload, dict):
        return True

    max_age = _max_age_seconds()
    updated_at = payload.get("updated_at")
    if max_age is None or not isinstance(updated_at, (int, float)):
        return True

    # Ignore a stale status file left behind by an earlier container run.
    if time.time() - updated_at > max_age:
        return True

    return bool(payload.get("notification_ok", True))


def healthcheck() -> bool:
    return is_alive() and notification_ok()


def main() -> int:
    alive = is_alive()
    notifier_ok = notification_ok()

    if not alive:
        print("monitor heartbeat is stale", file=sys.stderr)
    if not notifier_ok:
        print("notification path is unhealthy", file=sys.stderr)

    return 0 if alive and notifier_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
