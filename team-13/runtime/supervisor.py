"""
Runtime supervisor — runs news, moex, trader, and API workers in one container.

Usage (local, from team-13 with sibling repos):
  python -m runtime.supervisor

Docker:
  CMD ["python", "-m", "runtime.supervisor"]
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests

from runtime.workers import WorkerSpec, build_workers, get_project_paths

LOG = logging.getLogger("supervisor")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@dataclass
class WorkerState:
    spec: WorkerSpec
    process: Optional[subprocess.Popen] = None
    restarts: int = 0
    last_start: Optional[datetime] = None
    last_exit_code: Optional[int] = None


class Supervisor:
    def __init__(self, workers: list[WorkerSpec]):
        self.workers = [WorkerState(spec=w) for w in workers]
        self._running = True
        self._trader_started = False

    def start_worker(self, state: WorkerState) -> None:
        spec = state.spec
        env = os.environ.copy()
        env.update(spec.env)
        shared_dir = env.get("SHARED_DIR") or os.environ.get("SHARED_DIR", "/app/shared")
        py_parts: list[str] = []
        if shared_dir and Path(shared_dir).is_dir():
            py_parts.append(str(Path(shared_dir).resolve()))
        py_parts.append(str(spec.cwd))
        if env.get("PYTHONPATH"):
            py_parts.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(py_parts)

        log_dir = Path(spec.env.get("DATA_DIR", "data")) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{spec.name}.log"
        log_file = open(log_path, "a", encoding="utf-8")
        log_file.write(f"\n--- start {datetime.now().isoformat()} ---\n")
        log_file.flush()

        LOG.info("Starting %s: %s (cwd=%s)", spec.name, spec.command, spec.cwd)
        try:
            state.process = subprocess.Popen(
                spec.command,
                cwd=str(spec.cwd),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            state.last_start = datetime.now()
        except Exception as e:
            LOG.error("Failed to start %s: %s", spec.name, e)
            state.process = None

    def stop_worker(self, state: WorkerState, timeout: float = 10) -> None:
        proc = state.process
        if proc is None or proc.poll() is not None:
            return
        LOG.info("Stopping %s (pid=%s)", state.spec.name, proc.pid)
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                proc.kill()

    def _check_health(self, url: str, timeout: float = 3) -> bool:
        try:
            resp = requests.get(url, timeout=timeout)
            if resp.status_code >= 500:
                return False
            if "/health" in url:
                body = resp.json()
                status = (body.get("status") or "").lower()
                if status in ("error", "down"):
                    return False
                if status == "degraded" and body.get("db_ok") is False:
                    return False
            return True
        except Exception:
            return False

    def _dependencies_ready(self) -> bool:
        for state in self.workers:
            spec = state.spec
            if not spec.required_for_trader or not spec.health_url:
                continue
            if not self._check_health(spec.health_url):
                return False
        return True

    def _maybe_start_trader(self) -> None:
        if self._trader_started:
            return
        trader = self._get_state("trader_worker")
        if trader is None:
            return
        wait_timeout = int(os.environ.get("SUPERVISOR_STARTUP_TIMEOUT", "180"))
        deadline = time.time() + wait_timeout
        while self._running and time.time() < deadline:
            if self._dependencies_ready():
                LOG.info("Dependencies healthy — starting trader_worker")
                self.start_worker(trader)
                self._trader_started = True
                return
            LOG.info("Waiting for moex/news health before trader...")
            time.sleep(5)
        LOG.warning(
            "Starting trader_worker anyway (timeout or optional deps unavailable)"
        )
        self.start_worker(trader)
        self._trader_started = True

    def _get_state(self, name: str) -> Optional[WorkerState]:
        for s in self.workers:
            if s.spec.name == name:
                return s
        return None

    def run(self) -> int:
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

        for state in self.workers:
            if state.spec.name == "trader_worker":
                continue
            self.start_worker(state)
            time.sleep(2)

        self._maybe_start_trader()

        poll = float(os.environ.get("SUPERVISOR_POLL_SEC", "5"))
        while self._running:
            for state in self.workers:
                if state.spec.name == "trader_worker" and not self._trader_started:
                    continue
                proc = state.process
                if proc is None:
                    if state.spec.autorestart and state.restarts < state.spec.max_restarts:
                        self.start_worker(state)
                        state.restarts += 1
                    continue
                code = proc.poll()
                if code is None:
                    continue
                state.last_exit_code = code
                LOG.warning(
                    "Worker %s exited with code %s", state.spec.name, code
                )
                state.process = None
                if not self._running:
                    break
                if state.spec.autorestart and state.restarts < state.spec.max_restarts:
                    delay = min(30, 2 ** min(state.restarts, 5))
                    LOG.info("Restarting %s in %ss", state.spec.name, delay)
                    time.sleep(delay)
                    self.start_worker(state)
                    state.restarts += 1
                elif state.spec.name == "trader_worker":
                    LOG.error("trader_worker died and will not restart further")
            time.sleep(poll)

        self.shutdown()
        return 0

    def _handle_signal(self, signum, frame) -> None:
        LOG.info("Signal %s — shutting down", signum)
        self._running = False

    def shutdown(self) -> None:
        order = [
            "trader_worker",
            "dashboard_worker",
            "api_worker",
            "moex_http",
            "moex_ingest",
            "news_worker",
        ]
        by_name = {s.spec.name: s for s in self.workers}
        for name in order:
            if name in by_name:
                self.stop_worker(by_name[name])
        for state in self.workers:
            if state.spec.name not in order:
                self.stop_worker(state)


def main() -> int:
    paths = get_project_paths()
    for key, path in paths.items():
        if key == "data":
            continue
        if not path.exists():
            LOG.error("Missing %s directory: %s", key, path)
            LOG.error(
                "Set NEWS_DIR / MOEX_DIR / TRADER_DIR or build Docker image from repo root"
            )
            return 1

    workers = build_workers(paths, sys.executable)
    LOG.info("Supervisor paths: %s", {k: str(v) for k, v in paths.items()})
    return Supervisor(workers).run()


if __name__ == "__main__":
    sys.exit(main())
