import logging
from types import SimpleNamespace

import pytest

from avatar_worker import render_progress


def test_report_only_known_progress_once(tmp_path, caplog, monkeypatch):
    ticks = iter([1, 3, 5])
    monkeypatch.setattr(render_progress, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    path = tmp_path / "progress"
    checks = []
    observe = render_progress.observe_render(path, lambda: checks.append(True))
    observe()
    path.write_text("weights_loading\ninput content\nweights_1_of_8\nfirst_frames_decoded\n")
    with caplog.at_level(logging.INFO, logger=render_progress.LOG.name):
        observe()
        observe()
    assert checks == [True, True, True]
    assert [r.getMessage() for r in caplog.records] == [
        "InfiniteTalk progress=weights_loading",
        "InfiniteTalk progress=weights_1_of_8",
        "InfiniteTalk progress=first_frames_decoded",
    ]


@pytest.mark.parametrize(
    ("diagnostic", "reason"),
    [
        ("CUDA error: no kernel image is available for execution", "cuda_kernel_arch"),
        ("No operator found for memory_efficient_attention", "attention_backend"),
        ("avatar_stage: generate_infinitetalk.py saiu com código -9", "renderer_sigkill"),
        ("texto privado", "unclassified"),
    ],
)
def test_failure_reason_reports_only_the_classification(diagnostic, reason):
    assert render_progress.failure_reason(diagnostic) == reason


def test_failure_location_does_not_log_input_or_full_path():
    diagnostic = (
        '  File "/private/customer/job/multitalk.py", line 245, in generate_infinitetalk\n'
        '    private_input()\n'
        'RuntimeError: mensagem privada\n'
    )
    assert render_progress.failure_location(diagnostic) == (
        "RuntimeError@multitalk.py:245:generate_infinitetalk"
    )
    assert render_progress.failure_location("mensagem privada") == "-"
