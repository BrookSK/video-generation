"""One-request HTTP entry point for a Verda Batch Jobs replica."""

import fcntl
import hashlib
import hmac
import json
import logging
import os
import threading
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from avatar_worker.manifest import _load_checked, pull


def seed_cache(manifest: Path, models: Path) -> None:
    models.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    marker = models / f".estudioia-{digest}"
    with (models / ".estudioia-cache.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.is_file():
            return
        policy = _load_checked(manifest)
        if policy is None:
            raise ValueError("Model manifest rejected")
        pull(policy, models)
        marker.touch()


SHARED_ROUTES = {
    "estudioia-verda-dev": ("dev", 18000),
    "estudioia-verda-homolog": ("homolog", 18001),
    "estudioia-verda-prod": ("prod", 18002),
}


def select_worker_config(
    env: Mapping[str, str], request: dict, dispatch_id: str, job_id: str,
) -> Mapping[str, str]:
    if env.get("VERDA_BATCH_SHARED") != "true":
        return env

    worker_id = request.get("worker_id")
    signature = request.get("signature")
    if not isinstance(worker_id, str) or not isinstance(signature, str):
        raise ValueError("Missing shared Batch authentication")
    if worker_id not in SHARED_ROUTES or len(signature) != 64 or not signature.isascii():
        raise ValueError("Invalid shared Batch authentication")

    name, port = SHARED_ROUTES[worker_id]
    secrets = Path(env.get("VERDA_BATCH_SECRET_DIR", "/run/verda/estudioia"))
    tokens = {
        route: (secrets / f"{route}.token").read_text(encoding="ascii").strip()
        for route, _ in SHARED_ROUTES.values()
    }
    if not all(tokens.values()) or len(set(tokens.values())) != len(tokens):
        raise ValueError("Shared Batch requires distinct nonempty worker tokens")
    token = tokens[name]
    message = f"{worker_id}\n{dispatch_id}\n{job_id}".encode()
    expected = hmac.new(token.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise ValueError("Invalid shared Batch authentication")
    return {**env, "WORKER_ID": worker_id, "WORKER_TOKEN": token, "API_URL": f"http://127.0.0.1:{port}"}


def run_video(env: Mapping[str, str], dispatch_id: str, job_id: str) -> bool:
    from avatar_worker.supervisor import Supervisor, load_config

    config = load_config(env)
    seed_cache(config.video_runtime.manifest_path, config.video_runtime.models_dir)
    with httpx.Client(
        base_url=config.api_url,
        headers={"Authorization": f"Bearer {config.token}"},
        timeout=60,
        trust_env=False,
    ) as client:
        return Supervisor(config, client).process_next(dispatch_id=dispatch_id, job_id=job_id)


class BatchServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, port: int, config: Mapping[str, str]):
        self.config = config
        self.render_lock = threading.Lock()
        self.exit_code = 1
        super().__init__(("0.0.0.0", port), BatchHandler)


class BatchHandler(BaseHTTPRequestHandler):
    server: BatchServer

    def reply(self, status: int, result: dict) -> None:
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self) -> None:
        self.reply(200 if urlsplit(self.path).path == "/health" else 404, {})

    def do_POST(self) -> None:
        if not self.server.render_lock.acquire(blocking=False):
            self.reply(409, {})
            return
        try:
            self.run_job()
        finally:
            self.server.shutdown()

    def run_job(self) -> None:
        dispatch_id = None
        try:
            if urlsplit(self.path).path != "/render":
                self.reply(404, {"dispatch_id": None})
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024:
                raise ValueError
            request = json.loads(self.rfile.read(size))
            dispatch_id = str(UUID(request["dispatch_id"]))
            job_id = str(UUID(request["job_id"]))
        except (TypeError, ValueError, KeyError, AttributeError):
            self.reply(400, {"dispatch_id": dispatch_id})
            return
        try:
            config = select_worker_config(self.server.config, request, dispatch_id, job_id)
        except (OSError, ValueError):
            self.reply(403, {"dispatch_id": dispatch_id})
            return
        try:
            completed = run_video(config, dispatch_id, job_id)
        except Exception as exc:
            logging.error("Verda batch failed: %s", type(exc).__name__)
            self.reply(500, {"dispatch_id": dispatch_id})
            return
        self.reply(200 if completed else 409, {"dispatch_id": dispatch_id})
        self.server.exit_code = 0 if completed else 1

    def log_message(self, format, *args):
        # Only structured worker diagnostics are emitted.
        pass


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    config = os.environ.copy()
    if config.get("WORKER_KINDS") != "video":
        raise ValueError("Batch replicas accept only video jobs")
    with BatchServer(int(os.getenv("PORT", "8000")), config) as server:
        server.serve_forever(poll_interval=0.1)
        return server.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
