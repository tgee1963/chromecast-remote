"""Recent traffic with the TV, for the Connection log window."""
import threading
import time
from collections import deque

_lines = deque(maxlen=400)
_lock = threading.Lock()


def add(line: str) -> None:
    now = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
    with _lock:
        _lines.append(f"{stamp} {line}")


def dump() -> str:
    with _lock:
        return "\n".join(_lines) or "Nothing yet."


def clear() -> None:
    with _lock:
        _lines.clear()
