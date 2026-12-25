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

_CANDIDATE_QUEUE_CAPACITY = 64
_WRITE_QUEUE_CAPACITY = 64
_RESERVATION_PREFETCH = 32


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
                 batch_transform: Callable | None = None,
                 task_snapshot: Callable[[], dict[str, Any]] | None = None) -> None:
        self.database = database
        self.session = session
        self.event = event or (lambda _value: None)
        self.transform = transform or (lambda value: value)
        self.batch_transform = batch_transform
        self.task_snapshot = task_snapshot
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
        self._discovery_pause_ack = threading.Event()
        self._thread: threading.Thread | None = None
        self._candidate_threads: list[threading.Thread] = []
        self._writer_thread: threading.Thread | None = None
        # Keep enough work queued to hide candidate generation and SQLite
        # reservation latency behind the single native game call.  Native
        # generation itself remains strictly serial; these queues only prevent
        # the dispatcher from waiting on framework-side preparation.
        self._candidates: queue.Queue[str] = queue.Queue(maxsize=_CANDIDATE_QUEUE_CAPACITY)
        self._writes: queue.Queue[WriteItem | None] = queue.Queue(maxsize=_WRITE_QUEUE_CAPACITY)
        self._policy = RuntimePolicy(1, 2, 1, "high")
        self._policy_lock = threading.Lock()
        self._monitor: ResourceMonitor | None = None
        self._pause_started = 0.0
        self._paused_total = 0.0
        self._multithreading = False
        self._discovery_thread: threading.Thread | None = None
        self.lifecycle = threading.RLock()
        self.finishing = False
        # Keep candidate preparation from feeding the same coordinate through
        # the SQLite reservation path repeatedly during one run.  Database
        # reservation remains the authoritative cross-run guard.
        self._candidate_seen: set[str] = set()
        self._candidate_seen_lock = threading.Lock()
        # Incomplete reservations survive a crash or an interrupted stop.
        # They are replayed before fresh random candidates so a coordinate
        # cannot be permanently lost merely because generation was interrupted.
        self._recovery_systems: queue.Queue[dict[str, Any]] = queue.Queue()
        self._reserved_candidates: queue.Queue[str] = queue.Queue()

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
        self._discovery_pause_ack.clear()
        self._pause_started = 0.0
        self._paused_total = 0.0
        galaxy_index = int(galaxy_number) - 1
        # Keep both rolling windows across a fast stop/start.
        self._candidates = queue.Queue(maxsize=_CANDIDATE_QUEUE_CAPACITY)
        self._writes = queue.Queue(maxsize=_WRITE_QUEUE_CAPACITY)
        self._recovery_systems = queue.Queue()
        for pending in self.database.pending_systems(galaxy_index):
            self._recovery_systems.put(pending)
        self._reserved_candidates = queue.Queue()
        with self._candidate_seen_lock:
            self._candidate_seen.clear()
        self.state = ScanState(
            running=True, started=time.monotonic(),
            resources=snapshot.json(), policy=policy.json(),
        )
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

    def _recover_dispatch(self, owner: threading.Thread) -> None:
        # A failed generation has no UI stop request. Join the owner from
        # another thread and use exactly the normal release/acknowledgement path.
        with self.lifecycle:
            if self._thread is not owner:
                return
            try:
                self.stop()
            except Exception as error:
                with self.state.lock:
                    self.state.error = f"{self.state.error}；{error}"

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
        if any(worker is not threading.current_thread() and worker.is_alive()
               for worker in (thread, writer, discovery, *self._candidate_threads) if worker is not None):
            raise RuntimeError("勘测线程尚未退出，游戏函数调度仍在释放中")
        cancel_discovery = getattr(self.session, "cancel_pending_discovery_requests", None)
        if had_workers and callable(cancel_discovery):
            cancel_discovery()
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
        if not self._discovery_pause_ack.wait(5):
            raise RuntimeError("上传状态查询未能及时暂停")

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
            self._discovery_pause_ack.clear()
            self._pause.clear()
            self.state.paused = False

    def _wait_if_paused(self, ack: threading.Event | None = None) -> bool:
        while self._pause.is_set():
            # Resume and pause can both occur within one sleep interval.
            # Acknowledge the current pause, even if we never left this loop.
            if ack is not None:
                with self.state.lock:
                    if not self._pause.is_set():
                        break
                    if ack is self._writer_pause_ack:
                        producer_paused = self._runtime_pause_ack.is_set()
                        if not self._writes.empty():
                            break
                        if producer_paused:
                            ack.set()
                    else:
                        ack.set()
            if self._stop.wait(0.1):
                return False
        return not self._stop.is_set()

    def _wait_runtime_if_paused(self) -> bool:
        if not self._pause.is_set():
            return not self._stop.is_set()
        return self._wait_if_paused(self._runtime_pause_ack)

    def _current_policy(self) -> RuntimePolicy:
        with self._policy_lock:
            return self._policy

    @staticmethod
    def _native_batch_size(policy: RuntimePolicy, *, paced: bool = False) -> int:
        """Bound native batch work by the current resource-pressure policy."""
        if policy.pressure == "high":
            return 1
        if policy.pressure == "medium":
            if paced:
                return 1
            return min(4, max(2, policy.batch_size))
        if paced:
            # Two systems per batch keep paced bursts below the rolling hard
            # window while retaining the native batch round-trip savings.
            return 2
        return min(8, max(4, policy.batch_size * 2))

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
                with self._candidate_seen_lock:
                    if address in self._candidate_seen:
                        continue
                    self._candidate_seen.add(address)
                    # Bound memory for exceptionally long sessions while
                    # retaining enough history to suppress practical repeats.
                    if len(self._candidate_seen) > 131072:
                        self._candidate_seen.clear()
                        self._candidate_seen.add(address)
                try:
                    self._candidates.put(address, timeout=0.1)
                except queue.Full:
                    break

    def _writer_loop(self) -> None:
        pending: list[WriteItem] = []
        pending_since: float | None = None
        max_commit_latency = 0.20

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
                    if not self._wait_if_paused(self._writer_pause_ack):
                        return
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
                    len(pending) >= max(
                        8, min(32, self._current_policy().batch_size * 4)
                    )
                    or time.monotonic() - pending_since >= max_commit_latency
                ):
                    flush_pending()
        except Exception as error:
            with self.state.lock:
                self.state.error = f"数据库写入失败：{error}"
            self._stop.set()

    def _next_reserved(
        self,
        galaxy_index: int,
        pending_plan: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        try:
            pending = self._recovery_systems.get_nowait()
        except queue.Empty:
            pending = None
        if pending is not None:
            address = str(pending["system_portal"])
            # Refresh the plan snapshot for a resumed task.  The coordinate
            # remains the same, while current scoring/filter settings are
            # allowed to evolve between runs.
            self.database.update_pending_plan(
                galaxy_index, address, pending_plan or pending.get("pending_plan"),
                "recovery",
            )
            return address, "recovery"
        try:
            return self._reserved_candidates.get_nowait(), "random"
        except queue.Empty:
            pass
        for _ in range(10000):
            if not self._wait_runtime_if_paused():
                raise InterruptedError("勘测已停止")
            batch: list[str] = []
            try:
                batch.append(self._candidates.get(timeout=0.2))
            except queue.Empty:
                continue
            # Reserving several candidates in one SQLite transaction removes
            # a commit from the hot path for every system while keeping every
            # reserved coordinate durable and recoverable after interruption.
            target = max(
                8,
                min(
                    _RESERVATION_PREFETCH,
                    self._current_policy().batch_size * 8,
                ),
            )
            while len(batch) < target:
                try:
                    batch.append(self._candidates.get_nowait())
                except queue.Empty:
                    break
            accepted = self.database.reserve_many(
                galaxy_index, batch, pending_plan=pending_plan,
                recovery_source="random",
            )
            if accepted:
                for address in accepted[1:]:
                    self._reserved_candidates.put(address)
                return accepted[0], "random"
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
            if not self._wait_if_paused(self._discovery_pause_ack):
                break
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
                if self.rate_limit is not None and not self.limit.before_system(self._stop):
                    break
                execution_plan = (
                    self.execution_plan() if self.execution_plan is not None else None
                )
                reservation_plan = {
                    "execution_plan": execution_plan or {},
                    "task_snapshot": (
                        dict(self.task_snapshot() or {})
                        if self.task_snapshot is not None else {}
                    ),
                }
                batch_mode = bool(
                    getattr(self.session, "batch_survey_available", False)
                    and hasattr(self.session, "survey_systems")
                )
                batch_target = (
                    self._native_batch_size(
                        self._current_policy(),
                        paced=self.rate_limit is not None,
                    )
                    if batch_mode else 1
                )
                systems: list[str] = []
                while len(systems) < batch_target:
                    system, _recovery_source = self._next_reserved(
                        galaxy_index, reservation_plan,
                    )
                    systems.append(system)
                    if self._stop.is_set():
                        break
                if not systems:
                    break
                if self._stop.is_set():
                    raise InterruptedError("勘测已停止")
                if not self._wait_runtime_if_paused():
                    break
                requested_at = time.monotonic()
                if batch_mode and len(systems) > 1:
                    generated_list = self.session.survey_systems(
                        systems, galaxy_index, cancel=self._stop,
                        execution_plan=execution_plan,
                    )
                else:
                    generated_list = [self.session.survey_system(
                        systems[0], galaxy_index, cancel=self._stop,
                        execution_plan=execution_plan,
                    )]
                returned_at = time.monotonic()
                total_planets = sum(
                    len(generated.get("positions", []))
                    for generated in generated_list
                )
                if self.rate_limit is not None:
                    for generated in generated_list:
                        self.limit.system_returned(len(generated.get("positions", [])))
                if not self._wait_runtime_if_paused():
                    break
                if total_planets == 0:
                    raise RuntimeError("游戏没有返回有效星球信息")
                batch_rows: list[tuple[str, list[dict], list[dict]]] = []
                for system, generated in zip(systems, generated_list):
                    generated_positions = generated.get("positions", [])
                    if not generated_positions:
                        raise RuntimeError("游戏没有返回有效星球信息")
                    rows: list[dict] = []
                    # Upload state is intentionally queried only after an
                    # explicit user request. Status is display-only, so
                    # discovery lookups do not belong on the generation or
                    # scoring hot path.
                    candidates = [dict(item) for item in generated_positions]
                    transformed = (
                        self.batch_transform(candidates, scorer)
                        if self.batch_transform else map(self.transform, candidates)
                    )
                    for item in transformed:
                        if item is None:
                            continue
                        if not self._wait_runtime_if_paused():
                            raise InterruptedError("勘测已停止")
                        slot = int(item["slot"])
                        portal = planet_portal(system, slot)
                        item.update({
                            "system_upload_status": "PENDING_OR_UNAVAILABLE",
                            "system_upload_query_state": "NOT_QUERIED",
                            "system_upload_checked_at_ns": None,
                            "planet_upload_status": "PENDING_OR_UNAVAILABLE",
                            "planet_upload_query_state": "NOT_QUERIED",
                            "planet_upload_checked_at_ns": None,
                            "planet_upload_evidence": None,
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
                    batch_rows.append((system, rows, generated_positions))
                processed_at = time.monotonic()
                if self.rate_limit is not None and not self.limit.consume(
                    total_planets, self._stop,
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
                    self.timing["systems"] += len(systems)
                if not self._wait_runtime_if_paused():
                    break
                # A zero-hit system is still fully processed. Persist its
                # completion so it is not left reserved forever or revisited.
                for system, rows, _generated_positions in batch_rows:
                    while not self._stop.is_set():
                        try:
                            self._writes.put((galaxy_index, system, rows), timeout=0.2)
                            break
                        except queue.Full:
                            continue
                    if self._stop.is_set():
                        break
                if self._stop.is_set():
                    raise InterruptedError("勘测已停止")
                with self.state.lock:
                    self.state.systems += len(systems)
                    self.state.planets += total_planets
                    elapsed = max(
                        0.001,
                        time.monotonic() - self.state.started - self._paused_total,
                    )
                    self.state.rate = self.state.planets / elapsed
                    last_system, last_rows, last_positions = batch_rows[-1]
                    self.state.last_portal = (
                        last_rows[-1]["portal"] if last_rows
                        else planet_portal(
                            last_system, int(last_positions[-1]["slot"]))
                    )
                self.event(self.state.snapshot())
        except InterruptedError:
            pass
        except Exception as error:
            with self.state.lock:
                self.state.error = str(error)
        finally:
            try:
                scorer.close()
            except Exception as error:
                with self.state.lock:
                    self.state.error = self.state.error or str(error)
            self._stop.set()
            with self.state.lock:
                recover = bool(self.state.error) and not self.finishing
                if recover:
                    self.finishing = True
                self.state.running = False
                self.state.paused = False
            if recover:
                threading.Thread(target=self._recover_dispatch, args=(threading.current_thread(),),
                                 name="survey-release", daemon=True).start()
            while True:
                writer = self._writer_thread
                if writer is not None and not writer.is_alive():
                    break
                try:
                    self._writes.put(None, timeout=0.2)
                    break
                except queue.Full:
                    continue
