"""Carregamento e marcos de render para o checkout fixado do InfiniteTalk."""

import os
from pathlib import Path

from safetensors.torch import load_file


def report_progress(event: str) -> None:
    destination = os.environ.get("ESTUDIOIA_RENDER_PROGRESS")
    if destination:
        with Path(destination).open("a", encoding="ascii") as output:
            print(event, file=output)


def load_sharded_weights(model, weight_files) -> None:
    expected = set(model.state_dict())
    loaded = set()
    total = len(weight_files)
    report_progress("weights_loading")
    for index, filename in enumerate(weight_files, 1):
        state = load_file(filename, device="cpu")
        incompatible = model.load_state_dict(state, strict=False)
        if incompatible.unexpected_keys:
            raise RuntimeError("Checkpoint do InfiniteTalk contém parâmetros inesperados.")
        loaded.update(state)
        del state
        report_progress(f"weights_{index}_of_{total}")
    if expected - loaded:
        raise RuntimeError("Checkpoint do InfiniteTalk está incompleto.")
    report_progress("weights_loaded")
