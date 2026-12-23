from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..._runtime.resource_policy import (
    ResourceMonitor, RuntimePolicy, candidate_worker_capacity, choose_policy,
)
from ...integrations.game_session import GameSession
from ...integrations.upload_status import planet_upload_fields
from ..runtime_field_plan import compact_runtime_result
from ..batch_scoring import BatchScorer
from ...user_data.database import SurveyDatabase
from .random_address import TimeAddressGenerator, planet_portal
from .rate_limit import PlanetRateLimit, TARGET_RATE


@dataclass
class ScanState:
    running: bool = False
    paused: bool = False
    systems: int = 0
    planets: int = 0
    started: float = 0.0
    rate: float = 0.0
    error: str = ""
    last_portal: str = ""
    resources: dict[str, Any] = field(default_factory=dict)
    policy: dict[str, Any] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "running": self.running, "paused": self.paused,
                "systems": self.systems, "planets": self.planets,
                "rate": round(self.rate, 2), "error": self.error,
                "last_portal": self.last_portal,
                "resources": dict(self.resources), "policy": dict(self.policy),
            }


WriteItem = tuple[int, str, list[dict[str, Any]]]


class SurveyScanner:
    def __init__(self, database: SurveyDatabase, session: GameSession,
                 event: Callable[[dict[str, Any]], None] | None = None,
                 transform: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
                 execution_plan: Callable[[], dict[str, Any]] | None = None,
                 rate_limit: float | None = TARGET_RATE,
                 batch_transform: Callable | None = None) -> None:
        self.database = database
        self.session = session
        self.event = event or (lambda _value: None)
        self.transform = transform or (lambda value: value)
        self.batch_transform = batch_transform
        self.execution_plan = execution_plan
        self.addresses = TimeAddressGenerator()
        self.rate_limit = rate_limit
        self.limit = PlanetRateLimit(rate_limit or TARGET_RATE)
        self.state = ScanState()
        self.timing = {}
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._runtime_pause_ack = threading.Event()
        self._writer_pause_ack = threading.Event()
        self._thread: threading.Thread | None = None
        self._candidate_threads: list[threading.Thread] = []
        self._writer_thread: threading.Thread | None = None
        self._candidates: queue.Queue[str] = queue.Queue(maxsize=16)
        self._writes: queue.Queue[WriteItem | None] = queue.Queue(maxsize=16)
        self._policy = RuntimePolicy(1, 2, 1, "high")
        self._policy_lock = threading.Lock()
        self._monitor: ResourceMonitor | None = None
        self._pause_started = 0.0
        self._paused_total = 0.0
        self._multithreading = False
        self._discovery_thread: threading.Thread | None = None
        self.lifecycle = threading.RLock()
        self.finishing = False

    def start(self, galaxy_number: int, multithreading: bool = False) -> None:
        with self.lifecycle:
            self.require_released()
            self._start(galaxy_number, multithreading)

    def require_released(self) -> None:
        if self.finishing:
            raise RuntimeError("勘测尚未完成收尾，请重新停止勘测后再试")

    def _start(self, galaxy_number: int, multithreading: bool) -> None:
        if not 1 <= int(galaxy_number) <= 256:
            raise ValueError("周目必须在 1–256 之间")
        if self._thread and self._thread.is_alive():
            raise RuntimeError("勘测已经在运行")
        pid = self.session.prepare()
        self._monitor = ResourceMonitor(pid)
        snapshot = self._monitor.snapshot()
        self._multithreading = bool(multithreading)
        policy = choose_policy(snapshot, self._multithreading)
        with self._policy_lock:
            self._policy = policy
        self._stop.clear()
        self._pause.clear()
        self._runtime_pause_ack.clear()
        self._writer_pause_ack.clear()
        self._pause_started = 0.0
        self._paused_total = 0.0
        # Keep both rolling windows across a fast stop/start.
        self._candidates = queue.Queue(maxsize=16)
        self._writes = queue.Queue(maxsize=16)
        self.state = ScanState(
            running=True, started=time.monotonic(),
            resources=snapshot.json(), policy=policy.json(),
        )
        galaxy_index = int(galaxy_number) - 1
        worker_capacity = candidate_worker_capacity(
            snapshot.logical_cpus, self._multithreading,
        )
        self._candidate_threads = [
            threading.Thread(
                target=self._candidate_loop, args=(galaxy_index, index), daemon=True,
                name=f"survey-candidate-{index + 1}",
            )
            for index in range(worker_capacity)
        ]
        for thread in self._candidate_threads:
            thread.start()
        self._writer_thread = threading.Thread(
            target=self._writer_loop, daemon=True, name="survey-writer",
        )
        self._writer_thread.start()
        self._discovery_thread = threading.Thread(
            target=self._discovery_loop, daemon=True, name="survey-discovery",
        )
        self._discovery_thread.start()
        self._thread = threading.Thread(
            target=self._run, args=(galaxy_index,), daemon=True,
            name="survey-runtime",
        )
        self._thread.start()

    def stop(self) -> None:
        with self.lifecycle:
            self.finishing = True
            self._finish()
            self.finishing = False

    def _finish(self) -> None:
        had_workers = bool(
            self._thread is not None
            or self._writer_thread is not None
            or self._candidate_threads
        )
        self._stop.set()
        self._pause.clear()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=15)
        for candidate in self._candidate_threads:
            if candidate is not threading.current_thread():
                candidate.join(timeout=2)
        writer = self._writer_thread
        if writer and writer is not threading.current_thread():
            writer.join(timeout=5)
        discovery = self._discovery_thread
        if discovery and discovery is not threading.current_thread():
            discovery.join(timeout=3)
        cancel_discovery = getattr(
            self.session, "cancel_pending_discovery_requests", None,
        )
        if callable(cancel_discovery):
            cancel_discovery()
        if any(worker is not threading.current_thread() and worker.is_alive()
               for worker in (thread, writer, discovery, *self._candidate_threads) if worker is not None):
            raise RuntimeError("勘测线程尚未退出，游戏函数调度仍在释放中")
        self.database.request_background_checkpoint()
        release = getattr(self.session, "release_survey_dispatch", None)
        if had_workers and callable(release) and self.session.pid is not None:
            if not release(timeout=5.0):
                raise RuntimeError("游戏函数调度未能确认恢复空闲状态")
        self._thread = None
        self._writer_thread = None
        self._discovery_thread = None
        self._candidate_threads = []

    def pause(self) -> None:
        if not self.state.running:
            raise RuntimeError("勘测尚未运行")
        with self.state.lock:
            if self.state.paused:
                return
            self._pause_started = time.monotonic()
            self._pause.set()
            self.state.paused = True
        if not self._runtime_pause_ack.wait(15):
            raise RuntimeError("运行时调用未能及时暂停")
        if not self._writer_pause_ack.wait(5):
            raise RuntimeError("数据库写入未能及时暂停")

    def resume(self) -> None:
        if not self.state.running:
            raise RuntimeError("勘测尚未运行")
        with self.state.lock:
            if not self.state.paused:
                return
            self._paused_total += max(0.0, time.monotonic() - self._pause_started)
            self._pause_started = 0.0
            self._runtime_pause_ack.clear()
            self._writer_pause_ack.clear()
            self._pause.clear()
            self.state.paused = False

    def _wait_if_paused(self) -> bool:
        while self._pause.is_set():
            if self._stop.wait(0.1):
                return False
        return not self._stop.is_set()

    def _wait_runtime_if_paused(self) -> bool:
        if not self._pause.is_set():
            return not self._stop.is_set()
        self._runtime_pause_ack.set()
        return self._wait_if_paused()

    def _current_policy(self) -> RuntimePolicy:
        with self._policy_lock:
            return self._policy

    def _refresh_policy(self) -> None:
        if self._monitor is None:
            return
        snapshot = self._monitor.snapshot()
        policy = choose_policy(snapshot, self._multithreading)
        with self._policy_lock:
            self._policy = policy
        with self.state.lock:
            self.state.resources = snapshot.json()
            self.state.policy = policy.json()
        if not snapshot.game_running:
            raise RuntimeError("游戏进程已退出")
        if not snapshot.game_responding:
            raise RuntimeError("游戏当前无响应，勘测已停止")

    def _candidate_loop(self, galaxy_index: int, worker_index: int) -> None:
        while not self._stop.is_set():
            if not self._wait_if_paused():
                return
            if worker_index >= self._current_policy().candidate_workers:
                self._stop.wait(0.1)
                continue
            policy = self._current_policy()
            available = policy.queue_depth - self._candidates.qsize()
            if available <= 0:
                self._stop.wait(0.02)
                continue
            for address in self.addresses.next_batch(galaxy_index, min(policy.batch_size, available)):
                if self._stop.is_set() or self._pause.is_set():
                    break
                try:
                    self._candidates.put(address, timeout=0.1)
                except queue.Full:
                    break

    def _writer_loop(self) -> None:
        pending: list[WriteItem] = []
        pending_since: float | None = None
        max_commit_latency = 0.35

        def flush_pending() -> None:
            nonlocal pending_since
            if pending:
                self.database.commit_batch(pending)
                # A status response can arrive before this batch is committed.
                # Reapply already-received evidence after insertion, not a new RPC.
                for galaxy, _system, planets in pending:
                    for row in planets:
                        cached = self.session.cached_planet_upload_status(row["portal"], galaxy)
                        if cached:
                            self.database.update_planet_upload_status(cached)
                pending.clear()
            pending_since = None

        try:
            while True:
                if (self._pause.is_set() and self._runtime_pause_ack.is_set()
                        and self._writes.empty()):
                    flush_pending()
                    self._writer_pause_ack.set()
                    if not self._wait_if_paused():
                        return
                    self._writer_pause_ack.clear()
                timeout = 0.2
                if pending_since is not None:
                    timeout = max(
                        0.01,
                        min(timeout, max_commit_latency - (time.monotonic() - pending_since)),
                    )
                try:
                    item = self._writes.get(timeout=timeout)
                except queue.Empty:
                    flush_pending()
                    continue
                if item is None:
                    flush_pending()
                    return
                pending.append(item)
                if pending_since is None:
                    pending_since = time.monotonic()
                if (
                    len(pending) >= self._current_policy().batch_size
                    or time.monotonic() - pending_since >= max_commit_latency
                ):
                    flush_pending()
        except Exception as error:
            with self.state.lock:
                self.state.error = f"数据库写入失败：{error}"
            self._stop.set()

    def _next_reserved(self, galaxy_index: int) -> str:
        for _ in range(10000):
            if not self._wait_runtime_if_paused():
                raise InterruptedError("勘测已停止")
            try:
                address = self._candidates.get(timeout=0.2)
            except queue.Empty:
                continue
            if self.database.reserve(galaxy_index, address):
                return address
        raise RuntimeError("无法找到未勘测的新坐标")

    def _apply_discovery_status(self, result: dict[str, Any]) -> None:
        portal = str(result.get("system_portal", "")).upper()
        status = str(result.get("status", "PENDING_OR_UNAVAILABLE"))
        query_state = str(result.get("query_state", "PENDING"))
        if len(portal) != 12:
            return
        if portal[0] != "0":
            self.database.update_planet_upload_status(result)
            return
        self.database.update_system_upload_status(
            int(result.get("galaxy_index", 0)), portal, status, query_state,
            result.get("checked_at_ns"),
        )

    def _discovery_loop(self) -> None:
        while not self._stop.wait(0.2):
            try:
                for result in self.session.poll_system_upload_statuses():
                    self._apply_discovery_status(result)
            except Exception:
                # Discovery availability must never stop the survey or become
                # an implicit NOT_UPLOADED result.
                continue
        try:
            for result in self.session.poll_system_upload_statuses():
                self._apply_discovery_status(result)
        except Exception:
            pass

    def _run(self, galaxy_index: int) -> None:
        scorer = BatchScorer(self.session)
        self.timing = {"prepare": 0.0, "survey": 0.0, "results": 0.0, "pace": 0.0, "systems": 0}
        try:
            next_resource_refresh = time.monotonic() + 1.0
            while not self._stop.is_set():
                if not self._wait_runtime_if_paused():
                    break
                if time.monotonic() >= next_resource_refresh:
                    self._refresh_policy()
                    next_resource_refresh = time.monotonic() + 1.0
                batch_started = time.monotonic()
                paused_before = self._paused_total
                system = self._next_reserved(galaxy_index)
                try:
                    initial_upload = self.session.request_system_upload_status(
                        system, galaxy_index,
                    )
                except Exception:
                    initial_upload = {
                        "system_portal": system, "galaxy_index": galaxy_index,
                        "status": "PENDING_OR_UNAVAILABLE",
                        "query_state": "UNAVAILABLE",
                    }
                self._apply_discovery_status(initial_upload)
                execution_plan = (
                    self.execution_plan() if self.execution_plan is not None else None
                )
                if self.rate_limit is not None and not self.limit.before_system(self._stop):
                    break
                requested_at = time.monotonic()
                generated = self.session.survey_system(
                    system, galaxy_index, cancel=self._stop,
                    execution_plan=execution_plan,
                )
                returned_at = time.monotonic()
                generated_positions = generated.get("positions", [])
                processed_planets = len(generated_positions)
                if self.rate_limit is not None:
                    self.limit.system_returned(processed_planets)
                if not self._wait_runtime_if_paused():
                    break
                if processed_planets == 0:
                    raise RuntimeError("游戏没有返回有效星球信息")
                rows = []
                # Discovery is a display field, not a scoring/filter input.
                # Count every returned position but only query accepted planets.
                candidates = [dict(item) for item in generated_positions]
                transformed = (self.batch_transform(candidates, scorer) if self.batch_transform
                               else map(self.transform, candidates))
                for item in transformed:
                    if item is None:
                        continue
                    slot = int(item["slot"])
                    portal = planet_portal(system, slot)
                    try:
                        planet_upload = self.session.request_planet_upload_status(
                            portal, galaxy_index, item,
                        )
                    except Exception:
                        planet_upload = {}
                    item.update(planet_upload_fields(planet_upload, portal, galaxy_index))
                    item.update({
                        "system_upload_status": initial_upload.get(
                            "status", "PENDING_OR_UNAVAILABLE"
                        ),
                        "system_upload_query_state": initial_upload.get(
                            "query_state", "PENDING"
                        ),
                        "system_upload_checked_at_ns": initial_upload.get(
                            "checked_at_ns"
                        ),
                    })
                    item = compact_runtime_result(
                        item,
                        execution_plan.get("required_fields", ()) if execution_plan else (),
                    )
                    rows.append({
                        "portal": portal, "slot": slot,
                        "planet_size": int(item["planet_size"]),
                        "position": {"x": item["x"], "y": item["y"], "z": item["z"]},
                        "generation": dict(item),
                    })
                processed_at = time.monotonic()
                if self.rate_limit is not None and not self.limit.consume(
                    processed_planets, self._stop,
                    started=batch_started + (self._paused_total - paused_before),
                ):
                    raise InterruptedError("勘测已停止")
                if paused_before == self._paused_total:
                    for key, seconds in getattr(self.session, "last_survey_timing", {}).items():
                        self.timing[key] = self.timing.get(key, 0.0) + seconds
                    self.timing["prepare"] += requested_at - batch_started
                    self.timing["survey"] += returned_at - requested_at
                    self.timing["results"] += processed_at - returned_at
                    self.timing["pace"] += time.monotonic() - processed_at
                    self.timing["systems"] += 1
                if not self._wait_runtime_if_paused():
                    break
                # A zero-hit system is still fully processed. Persist its
                # completion so it is not left reserved forever or revisited.
                while not self._stop.is_set():
                    try:
                        self._writes.put((galaxy_index, system, rows), timeout=0.2)
                        break
                    except queue.Full:
                        continue
                if self._stop.is_set():
                    raise InterruptedError("勘测已停止")
                with self.state.lock:
                    self.state.systems += 1
                    self.state.planets += processed_planets
                    elapsed = max(
                        0.001,
                        time.monotonic() - self.state.started - self._paused_total,
                    )
                    self.state.rate = self.state.planets / elapsed
                    self.state.last_portal = (
                        rows[-1]["portal"] if rows
                        else planet_portal(system, int(generated_positions[-1]["slot"]))
                    )
                self.event(self.state.snapshot())
        except InterruptedError:
            pass
        except Exception as error:
            with self.state.lock:
                self.state.error = str(error)
        finally:
            scorer.close()
            self._stop.set()
            with self.state.lock:
                self.state.running = False
                self.state.paused = False
            while True:
                writer = self._writer_thread
                if writer is not None and not writer.is_alive():
                    break
                try:
                    self._writes.put(None, timeout=0.2)
                    break
                except queue.Full:
                    continue
