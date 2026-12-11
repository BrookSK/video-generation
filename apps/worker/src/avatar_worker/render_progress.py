"""Registra marcos e falhas do render sem publicar a saída bruta do subprocesso."""

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

LOG = logging.getLogger(__name__)
EVENT = re.compile(r"weights_loading|weights_[1-8]_of_8|weights_loaded|first_frames_decoded")
MEMORY_EVENTS = Path("/sys/fs/cgroup/memory.events")


def oom_kill_count() -> int | None:
    try:
        for line in MEMORY_EVENTS.read_text().splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0] == "oom_kill":
                return int(fields[1])
    except (OSError, ValueError):
        pass
    return None


def observe_render(path: Path, check: Callable[[], None]) -> Callable[[], None]:
    observed = set()
    next_read = 0.0

    def observe() -> None:
        nonlocal next_read
        check()
        now = time.monotonic()
        if now < next_read:
            return
        next_read = now + 1
        try:
            with path.open(encoding="ascii") as progress:
                events = progress.read(1024).splitlines()
        except (OSError, UnicodeError):
            return
        for event in events:
            if event not in observed and EVENT.fullmatch(event):
                observed.add(event)
                LOG.info("InfiniteTalk progress=%s", event)

    return observe
