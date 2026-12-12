"""Registra marcos e falhas do render sem publicar a saída bruta do subprocesso."""

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

LOG = logging.getLogger(__name__)
EVENT = re.compile(
    r"weights_loading|weights_[1-8]_of_8|weights_loaded|lora_loading|lora_loaded"
    r"|inference_started|first_frames_decoded"
)
MEMORY_EVENTS = Path("/sys/fs/cgroup/memory.events")
TRACE_FRAME = re.compile(
    r'^\s*File "[^"\r\n]*/([a-zA-Z_][a-zA-Z_0-9]*\.py)", line (\d{1,6}), '
    r'in ([a-zA-Z_][a-zA-Z_0-9]*|<module>)\s*$',
    re.MULTILINE,
)
TRACE_EXCEPTION = re.compile(
    r"^(?:[a-zA-Z_][a-zA-Z_0-9]*\.)*"
    r"(RuntimeError|ValueError|OSError|FileNotFoundError|ImportError|ModuleNotFoundError"
    r"|AssertionError|AttributeError|KeyError|TypeError|NotImplementedError|OutOfMemoryError):",
    re.MULTILINE,
)


def failure_location(diagnostic: str) -> str:
    """Recorta apenas metadados do traceback, sem mensagem, caminho ou expressão."""
    frames = TRACE_FRAME.findall(diagnostic)
    exceptions = TRACE_EXCEPTION.findall(diagnostic)
    if not frames:
        return "-"
    filename, line, function = frames[-1]
    exception = exceptions[-1] if exceptions else "unknown"
    return f"{exception}@{filename}:{line}:{function}"


def failure_reason(diagnostic: str) -> str:
    """Classifica sinais conhecidos sem copiar traceback nem entrada para os logs."""
    text = diagnostic.lower()
    for reason, markers in (
        ("cuda_kernel_arch", ("no kernel image", "invalid device function")),
        ("cuda_oom", ("cuda out of memory", "cuda error: out of memory")),
        ("cuda_runtime", ("cuda error:", "cublas_status", "cudnn_status")),
        ("attention_backend", ("no operator found for", "requires flash-attention version")),
        ("dependency_import", ("importerror:", "modulenotfounderror:")),
        ("missing_file", ("filenotfounderror:",)),
        ("invalid_tensor", ("size mismatch", "expected all tensors", "shape mismatch")),
        ("renderer_sigkill", ("saiu com código -9",)),
    ):
        if any(marker in text for marker in markers):
            return reason
    return "unclassified"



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
