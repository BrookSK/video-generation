import hashlib
import hmac
import json
import threading
from uuid import uuid4

import httpx
import pytest

from avatar_worker import verda_batch


@pytest.mark.parametrize(
    ("path", "render_error", "status", "exit_code"),
    [("/render?", False, 200, 0), ("/wrong?", False, 404, 1), ("/render?", True, 500, 1)],
)
def test_replica_replies_to_health_then_exits_after_owning_a_job(
    monkeypatch, path, render_error, status, exit_code
):
    dispatch = str(uuid4())
    job = str(uuid4())
    calls = []

    def render(_config, dispatch_id, job_id):
        calls.append((dispatch_id, job_id))
        if render_error:
            raise KeyError("models")
        return True

    monkeypatch.setattr(verda_batch, "run_video", render)
    config = {"WORKER_TOKEN": "test", "WORKER_KINDS": "video"}
    with verda_batch.BatchServer(0, config) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        with httpx.Client(base_url=base, timeout=5, trust_env=False) as client:
            assert client.get("/health").status_code == 200
            assert calls == []
            response = client.post(path, json={"dispatch_id": dispatch, "job_id": job})
            assert response.status_code == status
            assert response.json() == {"dispatch_id": None if status == 404 else dispatch}
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert server.exit_code == exit_code
        assert calls == ([] if status == 404 else [(dispatch, job)])


def test_complete_cache_is_reused_for_the_same_manifest(monkeypatch, tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"components": []}))
    models = tmp_path / "cache"
    calls = []
    monkeypatch.setattr(verda_batch, "_load_checked", lambda _: {})
    monkeypatch.setattr(verda_batch, "pull", lambda _, root: calls.append(root))
    verda_batch.seed_cache(path, models)
    verda_batch.seed_cache(path, models)
    assert calls == [models]


@pytest.mark.parametrize(
    ("environment", "port"), [("dev", 18000), ("homolog", 18001), ("prod", 18002)]
)
def test_shared_batch_routes_only_signed_job_to_its_environment(tmp_path, environment, port):
    for name in ("dev", "homolog", "prod"):
        (tmp_path / f"{name}.token").write_text(f"token-{name}")
    env = {"VERDA_BATCH_SHARED": "true", "VERDA_BATCH_SECRET_DIR": str(tmp_path)}
    worker = f"estudioia-verda-{environment}"
    dispatch, job = str(uuid4()), str(uuid4())
    message = f"{worker}\n{dispatch}\n{job}".encode()
    signature = hmac.new(f"token-{environment}".encode(), message, hashlib.sha256).hexdigest()
    request = {"worker_id": worker, "signature": signature}
    config = verda_batch.select_worker_config(env, request, dispatch, job)
    assert config["WORKER_ID"] == worker
    assert config["WORKER_TOKEN"] == f"token-{environment}"
    assert config["API_URL"] == f"http://127.0.0.1:{port}"
    with pytest.raises(ValueError, match="authentication"):
        verda_batch.select_worker_config(env, request, dispatch, str(uuid4()))
    with pytest.raises(ValueError, match="authentication"):
        verda_batch.select_worker_config(env, {}, dispatch, job)
    for name in ("dev", "homolog", "prod"):
        (tmp_path / f"{name}.token").write_text("shared-token")
    with pytest.raises(ValueError, match="distinct"):
        verda_batch.select_worker_config(env, request, dispatch, job)
