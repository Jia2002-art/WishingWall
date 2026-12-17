#!/usr/bin/env python3
"""WebSocket load test for the real-time comment wall.

Reference deployment target (see docs/SPEC.md §5.5):
  * 1,000 concurrent WebSocket connections (through Nginx -> 2 API replicas)
  * sustained 100 writes/s for 5 minutes
  * burst 300 writes/s for 10 seconds
  * mixed create / update / move / like ops from authenticated writers

What it does:
  1. Registers fresh throwaway accounts (``lt...``; password ``ltpass123456``)
     so every writer gets its own write-rate-limit bucket (30 writes/10s).
  2. Opens N WebSocket connections: W writers (authenticated), O observers
     (measure broadcast end-to-end latency) and the rest read-only guests
     (receive every broadcast, count fan-out delivery).
  3. Runs the two load phases and reports P50/P95/P99 ack latency (op send ->
     op.ack) and broadcast latency (op send -> observer receives card.*),
     error rate by phase, fan-out coverage, and (optional) Docker CPU/RSS.
  4. By default the clients are spread over ``--shards 5`` local processes
     (200 connections each), because one Python event loop cannot drain
     1,000 connections x 100 broadcasts/s without becoming the bottleneck.
     Use ``--shards 1`` for a single-process run; the JSON summary is identical
     (global percentiles are computed over merged latency samples).

Requirements:
  * Python 3.11+ and ``pip install websockets==13.1``
  * Wall running with Nginx on ``--base-url`` (default http://localhost:8088)
  * ``docker`` CLI on PATH for per-container CPU/RSS sampling (disable with
    ``--no-docker-stats``); run against the 2-replica deployment:
    ``docker compose up -d --scale api=2``

Notes:
  * Load data is left in MySQL/Redis; run ``scripts/reset_demo.sh`` afterwards.
  * The client uses uncompressed WS frames (``compression=None``) so the client
    process itself is less of a bottleneck; see docs/OPERATIONS.md.
  * Ack latency includes host loopback + WS framing on top of server processing;
    treat it as an upper bound for "server processed the op".
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import random
import re
import shutil
import statistics
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import websockets
except ImportError:  # pragma: no cover
    print("missing dependency: pip install websockets==13.1", file=sys.stderr)
    raise

PONG_TEXT = '{"type":"pong"}'
WRITER_PASSWORD = "ltpass123456"
OP_MIX = (
    ("create", 0.10),
    ("update", 0.20),
    ("move", 0.30),
    ("like", 0.40),
)
CARD_TEXT_BODY = "压测负载评论内容，用于验证广播扇出与事务提交性能，覆盖常见中文输入长度。" * 3


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * (p / 100.0)
    lower = math.floor(k)
    upper = math.ceil(k)
    if lower == upper:
        return round(ordered[int(k)], 2)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (k - lower), 2)


def describe(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "p50": None, "p95": None, "p99": None, "max": None, "avg": None}
    return {
        "count": len(values),
        "p50": pct(values, 50),
        "p95": pct(values, 95),
        "p99": pct(values, 99),
        "max": round(max(values), 2),
        "avg": round(statistics.fmean(values), 2),
    }


def frame_objects(raw: str) -> list[dict]:
    """Decode one server frame into message objects.

    The server sends a single JSON object per frame under light load, and a
    JSON array of objects when its outbound writer coalesces a backlog.
    """
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    return [data] if isinstance(data, dict) else []


def build_card_content(writer_idx: int, seq: int) -> str:
    # ~230 chars; wraps part in <b> to exercise server-side sanitising too.
    return f"<b>压测 #{writer_idx}-{seq}</b> {CARD_TEXT_BODY}"


def parse_mem_mib(text: str) -> float:
    match = re.match(r"([\d.]+)\s*([KMG]i?B)", text.strip())
    if not match:
        return 0.0
    value = float(match.group(1))
    unit = match.group(2)
    scale = {
        "B": 1 / (1024 * 1024),
        "KiB": 1 / 1024,
        "MiB": 1,
        "GiB": 1024,
        "KB": 1000 / (1024 * 1024),
        "MB": 1e6 / (1024 * 1024),
        "GB": 1e9 / (1024 * 1024),
    }
    return round(value * scale.get(unit, 1.0), 1)


def total_ram_gib() -> float | None:
    try:
        if platform.system() == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return round(status.ullTotalPhys / (1024**3), 1)
        elif hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            size = os.sysconf("SC_PAGE_SIZE")
            return round(pages * size / (1024**3), 1)
    except Exception:  # noqa: BLE001
        pass
    return None


# --------------------------------------------------------------------------- #
# HTTP registration
# --------------------------------------------------------------------------- #
def register_account(base_url: str, username: str, password: str, cookie_name: str) -> str:
    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/auth/register",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            cookies = resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"register {username} failed: HTTP {exc.code} {body[:200]}") from exc
    for header in cookies:
        first = header.split(";", 1)[0]
        if first.startswith(cookie_name + "="):
            return first.split("=", 1)[1]
    raise RuntimeError(f"register {username}: no {cookie_name} cookie in response")


async def register_writers(
    base_url: str, cookie_name: str, prefix: str, count: int, concurrency: int = 12
) -> list[tuple[str, str]]:
    sem = asyncio.Semaphore(concurrency)
    results: list[tuple[str, str] | None] = [None] * count

    async def one(idx: int) -> None:
        username = f"lt{prefix}{idx:03d}"
        async with sem:
            token = await asyncio.to_thread(register_account, base_url, username, WRITER_PASSWORD, cookie_name)
        results[idx] = (username, token)

    tasks = [asyncio.create_task(one(i)) for i in range(count)]
    try:
        await asyncio.gather(*tasks)
    except Exception:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return [item for item in results if item is not None]


# --------------------------------------------------------------------------- #
# Runtime state
# --------------------------------------------------------------------------- #
@dataclass
class Writer:
    idx: int
    username: str
    token: str
    ws: Any = None
    card_id: str | None = None
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass
class PendingOp:
    kind: str
    phase: str
    sent: float
    future: asyncio.Future | None = None


@dataclass
class State:
    run_id: str
    pending: dict[str, PendingOp] = field(default_factory=dict)
    op_sent: dict[str, tuple[str, float]] = field(default_factory=dict)
    e2e_seen: set[str] = field(default_factory=set)
    rr: int = 0


@dataclass
class Stats:
    ok: dict[str, int] = field(default_factory=lambda: {"sustained": 0, "burst": 0})
    failed: dict[str, int] = field(default_factory=lambda: {"sustained": 0, "burst": 0})
    total_ops: dict[str, int] = field(default_factory=lambda: {"sustained": 0, "burst": 0})
    errors: dict[str, Counter] = field(
        default_factory=lambda: {"sustained": Counter(), "burst": Counter()}
    )
    ack_ms: dict[str, list[float]] = field(default_factory=lambda: {"sustained": [], "burst": []})
    e2e_ms: dict[str, list[float]] = field(default_factory=lambda: {"sustained": [], "burst": []})
    dispatch_lag_ms: dict[str, list[float]] = field(
        default_factory=lambda: {"sustained": [], "burst": []}
    )
    guest_card_frames: int = 0
    guest_all_frames: int = 0
    guest_hints: Counter = field(default_factory=Counter)
    observer_card_frames: int = 0
    observer_errors: int = 0
    connection_errors: list[str] = field(default_factory=list)
    connected: dict[str, int] = field(default_factory=lambda: {"writers": 0, "observers": 0, "guests": 0})
    setup_seconds: float = 0.0


# --------------------------------------------------------------------------- #
# Socket loops
# --------------------------------------------------------------------------- #
async def writer_loop(writer: Writer, state: State, stats: Stats) -> None:
    ws = writer.ws
    try:
        async for raw in ws:
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8")
            if '"type":"ping"' in raw:
                async with writer.send_lock:
                    await ws.send(PONG_TEXT)
            if '"op.ack"' not in raw and '"op.error"' not in raw:
                continue
            for msg in frame_objects(raw):
                hint = msg.get("type")
                if hint not in ("op.ack", "op.error"):
                    continue
                op_id = msg.get("opId")
                if hint == "op.ack":
                    op = state.pending.pop(op_id, None)
                    if op is None:
                        continue
                    if op.future is not None:
                        if not op.future.done():
                            op.future.set_result(msg)
                    elif op.phase in stats.ack_ms:
                        stats.ok[op.phase] += 1
                        stats.ack_ms[op.phase].append((time.perf_counter() - op.sent) * 1000.0)
                else:
                    op = state.pending.pop(op_id, None)
                    if op is None:
                        continue
                    if op.future is not None:
                        if not op.future.done():
                            op.future.set_exception(RuntimeError(str(msg.get("message") or msg.get("code"))))
                    elif op.phase in stats.errors:
                        code = str(msg.get("code") or "ERROR")
                        stats.errors[op.phase][code] += 1
                        stats.failed[op.phase] += 1
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        stats.connection_errors.append(f"writer {writer.idx}: {type(exc).__name__}: {exc}")


async def observer_loop(ws: Any, state: State, stats: Stats) -> None:
    try:
        async for raw in ws:
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8")
            if '"type":"ping"' in raw:
                await ws.send(PONG_TEXT)
            if '"type":"card.' not in raw:
                continue
            for msg in frame_objects(raw):
                if not str(msg.get("type", "")).startswith("card."):
                    continue
                stats.observer_card_frames += 1
                op_id = msg.get("opId")
                if not op_id or op_id in state.e2e_seen:
                    continue
                info = state.op_sent.get(op_id)
                if info is None:
                    continue
                phase, sent = info
                if phase not in stats.e2e_ms:
                    continue
                state.e2e_seen.add(op_id)
                stats.e2e_ms[phase].append((time.perf_counter() - sent) * 1000.0)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        stats.observer_errors += 1


async def guest_loop(ws: Any, stats: Stats) -> None:
    try:
        async for raw in ws:
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8")
            if '"type":"ping"' in raw:
                await ws.send(PONG_TEXT)
            # Fast path: the server emits compact JSON (no spaces), so event
            # types can be counted without decoding every object in Python.
            # Load-test cards never embed a literal "type":"card. fragment.
            cards = raw.count('"type":"card.')
            presence = raw.count('"type":"presence.updated"')
            snapshots = raw.count('"type":"sync.snapshot"')
            if cards:
                stats.guest_card_frames += cards
                stats.guest_hints["card.*"] += cards
            if presence:
                stats.guest_hints["presence.updated"] += presence
            if snapshots:
                stats.guest_hints["sync.snapshot"] += snapshots
            stats.guest_all_frames += cards + presence + snapshots
            if not (cards or presence or snapshots):
                stats.guest_hints[f"raw:{raw[:24]!r}"] += 1
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        stats.connection_errors.append(f"guest: {type(exc).__name__}: {exc}")


async def open_socket(ws_url: str, origin: str, token: str | None) -> Any:
    kwargs: dict[str, Any] = {
        "origin": origin,
        "compression": None,
        "max_size": None,
        "max_queue": 512,
        "open_timeout": 30,
        "ping_interval": None,
    }
    if token:
        kwargs["extra_headers"] = {"Cookie": f"ww_session={token}"}
    ws = await websockets.connect(ws_url, **kwargs)
    first = await asyncio.wait_for(ws.recv(), timeout=45)
    if isinstance(first, (bytes, bytearray)):
        first = first.decode("utf-8")
    msgs = frame_objects(first)
    if not msgs:
        await ws.close()
        raise RuntimeError("first WS frame is not JSON")
    # The snapshot is the first message of the first frame (possibly batched
    # with events buffered before the snapshot was flushed).
    if msgs[0].get("type") != "sync.snapshot":
        await ws.close()
        raise RuntimeError(f"first WS frame is {msgs[0].get('type')!r}, expected sync.snapshot")
    return ws


async def connect_all(
    ws_url: str,
    origin: str,
    writers: list[Writer],
    observers: int,
    guests: int,
    state: State,
    stats: Stats,
    concurrency: int,
    tasks: list[asyncio.Task],
) -> list[Any]:
    sem = asyncio.Semaphore(concurrency)
    all_ws: list[Any] = []
    lock = asyncio.Lock()

    async def connect_one(token: str | None) -> Any:
        async with sem:
            ws = await open_socket(ws_url, origin, token)
        async with lock:
            all_ws.append(ws)
        return ws

    async def connect_writer(writer: Writer) -> None:
        ws = await connect_one(writer.token)
        writer.ws = ws
        stats.connected["writers"] += 1
        tasks.append(asyncio.create_task(writer_loop(writer, state, stats)))

    async def connect_observer() -> None:
        ws = await connect_one(None)
        stats.connected["observers"] += 1
        tasks.append(asyncio.create_task(observer_loop(ws, state, stats)))

    async def connect_guest() -> None:
        ws = await connect_one(None)
        stats.connected["guests"] += 1
        tasks.append(asyncio.create_task(guest_loop(ws, stats)))

    pending: list[asyncio.Task] = []
    pending.extend(asyncio.create_task(connect_writer(w)) for w in writers)
    pending.extend(asyncio.create_task(connect_observer()) for _ in range(observers))
    pending.extend(asyncio.create_task(connect_guest()) for _ in range(guests))
    try:
        await asyncio.gather(*pending)
    except Exception:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        raise
    return all_ws


# --------------------------------------------------------------------------- #
# Setup + load phases
# --------------------------------------------------------------------------- #
async def setup_writer_cards(writers: list[Writer], state: State) -> None:
    loop = asyncio.get_running_loop()
    futures: list[asyncio.Future] = []
    for writer in writers:
        op_id = f"setup-{state.run_id}-{writer.idx}"
        fut = loop.create_future()
        state.pending[op_id] = PendingOp(kind="setup", phase="setup", sent=time.perf_counter(), future=fut)
        x = 200.0 + (writer.idx * 137) % 1420
        y = 200.0 + (writer.idx * 211) % 620
        payload = {
            "type": "card.create",
            "opId": op_id,
            "x": x,
            "y": y,
            "contentHtml": build_card_content(writer.idx, 0),
        }
        async with writer.send_lock:
            await writer.ws.send(json.dumps(payload, ensure_ascii=False))
        futures.append(fut)
    try:
        await asyncio.wait_for(asyncio.gather(*futures), timeout=90)
    except Exception as exc:
        print(f"setup failed: {exc}", file=sys.stderr, flush=True)
        raise
    for writer, fut in zip(writers, futures):
        card = fut.result().get("result", {}).get("card")
        if not card or not card.get("id"):
            raise RuntimeError(f"setup card missing for writer {writer.idx}")
        writer.card_id = card["id"]


async def run_phase(
    name: str,
    rate: float,
    seconds: float,
    writers: list[Writer],
    state: State,
    stats: Stats,
    rng: random.Random,
) -> None:
    total = max(1, int(round(rate * seconds)))
    stats.total_ops[name] = total
    interval = 1.0 / rate
    start = time.perf_counter()
    rr = state.rr
    for i in range(total):
        target = start + i * interval
        delay = target - time.perf_counter()
        if delay > 0:
            await asyncio.sleep(delay)
        stats.dispatch_lag_ms[name].append(max(0.0, (time.perf_counter() - target) * 1000.0))

        writer = writers[rr % len(writers)]
        rr += 1
        roll = rng.random()
        acc = 0.0
        kind = "like"
        for candidate, weight in OP_MIX:
            acc += weight
            if roll < acc:
                kind = candidate
                break

        op_id = f"{state.run_id}-{name[0]}-{i}"
        if kind == "create":
            payload = {
                "type": "card.create",
                "opId": op_id,
                "x": float(100 + rng.randrange(1620)),
                "y": float(100 + rng.randrange(800)),
                "contentHtml": build_card_content(writer.idx, i),
            }
        elif kind == "update":
            payload = {
                "type": "card.update",
                "opId": op_id,
                "cardId": writer.card_id,
                "contentHtml": build_card_content(writer.idx, i),
            }
        elif kind == "move":
            payload = {
                "type": "card.move",
                "opId": op_id,
                "cardId": writer.card_id,
                "x": float(150 + rng.randrange(1520)),
                "y": float(50 + rng.randrange(900)),
            }
        else:
            other = writers[(writer.idx + 1 + rng.randrange(len(writers) - 1)) % len(writers)]
            payload = {"type": "card.like", "opId": op_id, "cardId": other.card_id}

        sent = time.perf_counter()
        state.pending[op_id] = PendingOp(kind=kind, phase=name, sent=sent)
        state.op_sent[op_id] = (name, sent)
        try:
            async with writer.send_lock:
                await writer.ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            state.pending.pop(op_id, None)
            state.op_sent.pop(op_id, None)
            stats.errors[name]["SEND_FAILED"] += 1
            stats.failed[name] += 1
    state.rr = rr


async def wait_quiet(stats: Stats, quiet: float, timeout: float) -> None:
    """Wait until no guest/observer frames arrived for ``quiet`` seconds."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last_total = stats.guest_all_frames + stats.observer_card_frames
    last_change = loop.time()
    while loop.time() < deadline:
        await asyncio.sleep(0.05)
        total = stats.guest_all_frames + stats.observer_card_frames
        if total != last_total:
            last_total = total
            last_change = loop.time()
        elif loop.time() - last_change >= quiet:
            return


async def sync_barrier(sync_dir: str, index: int, count: int, timeout: float = 180.0) -> None:
    """File-based barrier so every shard starts its load phases together.

    Each shard marks itself ready after setup; the orchestrator drops a ``go``
    file once all shards are ready. A shared start keeps fan-out coverage
    measurements aligned (no shard measures while another is still setting up).
    """
    root = Path(sync_dir)
    (root / f"ready-{index}").write_text("1", encoding="utf-8")
    deadline = time.monotonic() + timeout
    while not (root / "go").exists():
        if (root / "abort").exists():
            raise RuntimeError("another shard failed during setup")
        if time.monotonic() > deadline:
            raise RuntimeError(f"shard {index} timed out waiting for go file")
        await asyncio.sleep(0.02)


async def wait_phase_done(name: str, state: State, stats: Stats, timeout: float = 30.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if not any(op.phase == name for op in state.pending.values()):
            return
        await asyncio.sleep(0.05)
    for op_id, op in list(state.pending.items()):
        if op.phase == name:
            state.pending.pop(op_id, None)
            if op.future is not None:
                if not op.future.done():
                    op.future.set_exception(RuntimeError("timeout"))
            else:
                stats.errors[name]["TIMEOUT"] += 1
                stats.failed[name] += 1


# --------------------------------------------------------------------------- #
# Docker stats sampler
# --------------------------------------------------------------------------- #
async def docker_stats_sampler(stop: asyncio.Event, interval: float, samples: dict[str, list[tuple[float, float]]]) -> None:
    fmt = "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}"
    while not stop.is_set():
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker",
                "stats",
                "--no-stream",
                "--format",
                fmt,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            for line in out.decode("utf-8", "replace").splitlines():
                parts = line.split("|")
                if len(parts) < 3:
                    continue
                name = parts[0].strip()
                if not name.startswith("wishingwall-"):
                    continue
                try:
                    cpu = float(parts[1].strip().rstrip("%"))
                except ValueError:
                    cpu = 0.0
                mem = parse_mem_mib(parts[2].split("/")[0].strip())
                samples[name].append((cpu, mem))
        except Exception:  # noqa: BLE001
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


def summarize_docker_samples(samples: dict[str, list[tuple[float, float]]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in sorted(samples):
        values = samples[name]
        if not values:
            continue
        cpus = [item[0] for item in values]
        mems = [item[1] for item in values]
        result[name] = {
            "samples": len(values),
            "cpuAvgPct": round(statistics.fmean(cpus), 1),
            "cpuMaxPct": round(max(cpus), 1),
            "rssAvgMiB": round(statistics.fmean(mems), 1),
            "rssMaxMiB": round(max(mems), 1),
        }
    return result


# --------------------------------------------------------------------------- #
# Single-process run (also used for each shard process)
# --------------------------------------------------------------------------- #
async def run(args: argparse.Namespace) -> dict[str, Any]:
    base_url = args.base_url.rstrip("/")
    ws_url = args.ws_url or (base_url.replace("http://", "ws://", 1).replace("https://", "wss://", 1) + "/ws")
    origin = args.origin or base_url
    guests = args.connections - args.writers - args.observers
    if guests < 0:
        raise SystemExit("--connections must be >= --writers + --observers")

    started = datetime.now(timezone.utc)
    base_run_id = args.run_id or f"{int(time.time()) % 1000000:06d}"
    shard_label = f"[shard {args.shard_index + 1}/{args.shard_count}] " if args.shard_index is not None else ""
    run_prefix = f"{base_run_id}{args.shard_index:02d}" if args.shard_index is not None else base_run_id
    print(
        f"[loadtest] {shard_label}run {base_run_id}: {args.connections} conns = "
        f"{args.writers} writers + {args.observers} observers + {guests} guests",
        flush=True,
    )
    print(
        f"[loadtest] {shard_label}phases: sustained {args.sustained_rate:g} op/s x {args.sustained_seconds:g}s, "
        f"burst {args.burst_rate:g} op/s x {args.burst_seconds:g}s",
        flush=True,
    )
    print(f"[loadtest] {shard_label}target {base_url} (ws {ws_url}, origin {origin})", flush=True)

    setup_start = time.perf_counter()
    accounts = await register_writers(
        base_url, args.cookie_name, run_prefix, args.writers, args.register_concurrency
    )
    print(
        f"[loadtest] {shard_label}registered {len(accounts)} writer accounts in {time.perf_counter() - setup_start:.1f}s",
        flush=True,
    )
    writers = [Writer(idx=i, username=name, token=token) for i, (name, token) in enumerate(accounts)]

    state = State(run_id=run_prefix)
    stats = Stats()
    tasks: list[asyncio.Task] = []
    all_ws: list[Any] = []
    sampler_stop = asyncio.Event()
    samples: dict[str, list[tuple[float, float]]] = defaultdict(list)
    sampler_task: asyncio.Task | None = None
    phase_times: dict[str, float] = {}
    try:
        connect_start = time.perf_counter()
        all_ws = await connect_all(
            ws_url, origin, writers, args.observers, guests, state, stats, args.connect_concurrency, tasks
        )
        print(
            f"[loadtest] {shard_label}connected {len(all_ws)} sockets in {time.perf_counter() - connect_start:.1f}s "
            f"(writers={stats.connected['writers']}, observers={stats.connected['observers']}, guests={stats.connected['guests']})",
            flush=True,
        )

        await setup_writer_cards(writers, state)

        if args.sync_dir:
            # Wait for every shard to finish setup, then flush the setup
            # broadcasts before arming the counters.
            await sync_barrier(args.sync_dir, args.shard_index or 0, args.shard_count)
        await wait_quiet(stats, quiet=0.8, timeout=45.0)
        stats.guest_card_frames = 0
        stats.guest_all_frames = 0
        stats.guest_hints.clear()
        stats.observer_card_frames = 0
        stats.setup_seconds = round(time.perf_counter() - setup_start, 1)

        if args.docker_stats:
            sampler_task = asyncio.create_task(docker_stats_sampler(sampler_stop, args.stats_interval, samples))

        rng = random.Random(args.seed)
        for name, rate, seconds in (
            ("sustained", args.sustained_rate, args.sustained_seconds),
            ("burst", args.burst_rate, args.burst_seconds),
        ):
            planned = max(1, int(round(rate * seconds)))
            print(
                f"[loadtest] {shard_label}phase {name} starting: {rate:g} op/s x {seconds:g}s ({planned} ops)",
                flush=True,
            )
            t0 = time.perf_counter()
            await run_phase(name, rate, seconds, writers, state, stats, rng)
            dispatch_done = time.perf_counter()
            await wait_phase_done(name, state, stats, timeout=30.0)
            # Let late broadcasts land so the fan-out count is not truncated.
            await wait_quiet(stats, quiet=1.0, timeout=15.0)
            phase_times[name] = round(time.perf_counter() - t0, 2)
            print(
                f"[loadtest] {shard_label}phase {name} done in {phase_times[name]:.1f}s: "
                f"ok={stats.ok[name]} failed={stats.failed[name]} "
                f"ack_p95={pct(stats.ack_ms[name], 95)}ms dispatch_done_after={dispatch_done - t0:.1f}s",
                flush=True,
            )
    finally:
        sampler_stop.set()
        for task in tasks:
            task.cancel()
        try:
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=3)
        except asyncio.TimeoutError:
            pass
        if sampler_task is not None:
            sampler_task.cancel()
            await asyncio.gather(sampler_task, return_exceptions=True)
        # Abort transports instead of waiting on a graceful close handshake:
        # the server is busy draining fan-out and we don't need the close frame.
        for ws in all_ws:
            try:
                ws.close_transport()
            except Exception:  # noqa: BLE001
                pass

    finished = datetime.now(timezone.utc)
    phase_results: dict[str, Any] = {}
    for name in ("sustained", "burst"):
        ok = stats.ok[name]
        failed = stats.failed[name]
        total = stats.total_ops[name]
        phase_results[name] = {
            "rate": args.sustained_rate if name == "sustained" else args.burst_rate,
            "seconds": args.sustained_seconds if name == "sustained" else args.burst_seconds,
            "phaseSeconds": phase_times.get(name),
            "plannedOps": total,
            "ok": ok,
            "failed": failed,
            "errorRatePct": round(failed / total * 100.0, 3) if total else None,
            "errorTypes": dict(stats.errors[name]),
            "ackLatencyMs": describe(stats.ack_ms[name]),
            "e2eBroadcastMs": describe(stats.e2e_ms[name]),
            "dispatchLagMs": describe(stats.dispatch_lag_ms[name]),
        }

    expected_guest_frames = (stats.ok["sustained"] + stats.ok["burst"]) * stats.connected["guests"]
    summary = {
        "startedAt": started.isoformat(),
        "finishedAt": finished.isoformat(),
        "runId": base_run_id,
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "logicalCpus": os.cpu_count(),
            "totalRamGiB": total_ram_gib(),
            "python": platform.python_version(),
            "websockets": websockets.__version__,
        },
        "config": {
            "baseUrl": base_url,
            "wsUrl": ws_url,
            "connections": args.connections,
            "writers": args.writers,
            "observers": args.observers,
            "guests": guests,
            "opMix": dict(OP_MIX),
            "compression": None,
            "dockerStats": bool(args.docker_stats),
        },
        "connect": {
            "connected": stats.connected,
            "total": sum(stats.connected.values()),
            "connectionErrors": len(stats.connection_errors),
            "connectionErrorSamples": stats.connection_errors[:5],
            "observerErrors": stats.observer_errors,
            "setupSeconds": stats.setup_seconds,
        },
        "phases": phase_results,
        "fanout": {
            "guestConnections": stats.connected["guests"],
            "guestCardFrames": stats.guest_card_frames,
            "guestAllFrames": stats.guest_all_frames,
            "guestHintCounts": dict(stats.guest_hints.most_common(8)),
            "observerCardFrames": stats.observer_card_frames,
            "expectedGuestCardFrames": expected_guest_frames,
            "coveragePct": round(stats.guest_card_frames / expected_guest_frames * 100.0, 2)
            if expected_guest_frames
            else None,
        },
        "dockerStats": summarize_docker_samples(samples),
        "_raw": {
            "ack": stats.ack_ms,
            "e2e": stats.e2e_ms,
            "dispatchLag": stats.dispatch_lag_ms,
        },
    }
    return summary


# --------------------------------------------------------------------------- #
# Multi-process orchestrator
# --------------------------------------------------------------------------- #
def _split(total: int, shards: int, index: int) -> int:
    base, rem = divmod(total, shards)
    return base + (1 if index < rem else 0)


def _aggregate_shards(
    children: list[dict[str, Any]],
    args: argparse.Namespace,
    samples: dict[str, list[tuple[float, float]]],
    started: datetime,
    finished: datetime,
    wall_seconds: float,
    run_id: str,
) -> dict[str, Any]:
    raw: dict[str, dict[str, list[float]]] = {
        "ack": {"sustained": [], "burst": []},
        "e2e": {"sustained": [], "burst": []},
        "dispatchLag": {"sustained": [], "burst": []},
    }
    connected = {"writers": 0, "observers": 0, "guests": 0}
    conn_errors: list[str] = []
    observer_errors = 0
    guest_all_frames = 0
    observer_card_frames = 0
    setup_seconds = 0.0
    for child in children:
        c = child["connect"]
        guest_all_frames += child["fanout"].get("guestAllFrames", 0)
        observer_card_frames += child["fanout"].get("observerCardFrames", 0)
        for key in connected:
            connected[key] += c["connected"].get(key, 0)
        conn_errors.extend(c.get("connectionErrorSamples", [])[: max(0, 5 - len(conn_errors))])
        observer_errors += c.get("observerErrors", 0)
        setup_seconds = max(setup_seconds, c.get("setupSeconds", 0.0))
        child_raw = child.get("_raw", {})
        for group in raw:
            for phase in ("sustained", "burst"):
                raw[group][phase].extend(child_raw.get(group, {}).get(phase, []))

    phases: dict[str, Any] = {}
    for name in ("sustained", "burst"):
        ok = sum(child["phases"][name]["ok"] for child in children)
        failed = sum(child["phases"][name]["failed"] for child in children)
        planned = sum(child["phases"][name]["plannedOps"] for child in children)
        error_types: Counter = Counter()
        for child in children:
            error_types.update(child["phases"][name].get("errorTypes", {}))
        phases[name] = {
            "rate": args.sustained_rate if name == "sustained" else args.burst_rate,
            "seconds": args.sustained_seconds if name == "sustained" else args.burst_seconds,
            "phaseSeconds": max(child["phases"][name].get("phaseSeconds") or 0 for child in children),
            "plannedOps": planned,
            "ok": ok,
            "failed": failed,
            "errorRatePct": round(failed / planned * 100.0, 3) if planned else None,
            "errorTypes": dict(error_types),
            "ackLatencyMs": describe(raw["ack"][name]),
            "e2eBroadcastMs": describe(raw["e2e"][name]),
            "dispatchLagMs": describe(raw["dispatchLag"][name]),
        }

    guest_frames = sum(child["fanout"]["guestCardFrames"] for child in children)
    # Every guest connection receives every broadcast, regardless of which shard
    # produced the op. The expectation is therefore global: all successful ops
    # multiplied by all guest connections (not per-shard ops x per-shard guests).
    total_ok = phases["sustained"]["ok"] + phases["burst"]["ok"]
    expected_frames = total_ok * connected["guests"]
    per_shard = []
    for index, child in enumerate(children):
        per_shard.append(
            {
                "shard": index,
                "connections": child["connect"]["total"],
                "connected": child["connect"]["connected"],
                "connectionErrors": child["connect"]["connectionErrors"],
                "sustainedOk": child["phases"]["sustained"]["ok"],
                "sustainedFailed": child["phases"]["sustained"]["failed"],
                "burstOk": child["phases"]["burst"]["ok"],
                "burstFailed": child["phases"]["burst"]["failed"],
                "ackP95Sustained": child["phases"]["sustained"]["ackLatencyMs"]["p95"],
                "ackP95Burst": child["phases"]["burst"]["ackLatencyMs"]["p95"],
            }
        )

    return {
        "startedAt": started.isoformat(),
        "finishedAt": finished.isoformat(),
        "runId": run_id,
        "host": children[0]["host"] if children else {},
        "config": {
            "baseUrl": args.base_url.rstrip("/"),
            "wsUrl": args.ws_url
            or (args.base_url.rstrip("/").replace("http://", "ws://", 1).replace("https://", "wss://", 1) + "/ws"),
            "connections": args.connections,
            "writers": args.writers,
            "observers": args.observers,
            "guests": args.connections - args.writers - args.observers,
            "shards": args.shards,
            "opMix": dict(OP_MIX),
            "compression": None,
            "dockerStats": bool(args.docker_stats),
        },
        "connect": {
            "connected": connected,
            "total": sum(connected.values()),
            "connectionErrors": sum(child["connect"]["connectionErrors"] for child in children),
            "connectionErrorSamples": conn_errors,
            "observerErrors": observer_errors,
            "setupSeconds": setup_seconds,
        },
        "phases": phases,
        "fanout": {
            "guestConnections": connected["guests"],
            "guestCardFrames": guest_frames,
            "guestAllFrames": guest_all_frames,
            "observerCardFrames": observer_card_frames,
            "expectedGuestCardFrames": expected_frames,
            "coveragePct": round(guest_frames / expected_frames * 100.0, 2) if expected_frames else None,
        },
        "dockerStats": summarize_docker_samples(samples),
        "wallClockSeconds": round(wall_seconds, 1),
        "perShard": per_shard,
    }


async def run_sharded(args: argparse.Namespace) -> dict[str, Any]:
    shards = args.shards
    if args.writers < shards:
        raise SystemExit("--writers must be >= --shards (each shard needs at least one writer)")
    base_run_id = args.run_id or f"{int(time.time()) % 1000000:06d}"
    tmpdir = tempfile.mkdtemp(prefix="ww-loadtest-")
    script = str(Path(__file__).resolve())
    started_dt = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    print(
        f"[loadtest] orchestrating {args.connections} conns ({args.writers} writers, {args.observers} observers) "
        f"over {shards} processes; run {base_run_id}",
        flush=True,
    )

    stop = asyncio.Event()
    samples: dict[str, list[tuple[float, float]]] = defaultdict(list)
    sampler_task: asyncio.Task | None = None
    if args.docker_stats:
        sampler_task = asyncio.create_task(docker_stats_sampler(stop, args.stats_interval, samples))

    procs: list[asyncio.subprocess.Process] = []
    files: list[str] = []
    sync_dir = os.path.join(tmpdir, "sync")
    os.makedirs(sync_dir, exist_ok=True)
    try:
        for index in range(shards):
            conns_i = _split(args.connections, shards, index)
            writers_i = _split(args.writers, shards, index)
            observers_i = _split(args.observers, shards, index)
            out_file = os.path.join(tmpdir, f"shard-{index}.json")
            files.append(out_file)
            cmd = [
                sys.executable,
                script,
                "--shards",
                "1",
                "--shard-index",
                str(index),
                "--shard-count",
                str(shards),
                "--run-id",
                base_run_id,
                "--base-url",
                args.base_url,
                "--cookie-name",
                args.cookie_name,
                "--connections",
                str(conns_i),
                "--writers",
                str(writers_i),
                "--observers",
                str(observers_i),
                "--sustained-rate",
                repr(args.sustained_rate / shards),
                "--sustained-seconds",
                repr(args.sustained_seconds),
                "--burst-rate",
                repr(args.burst_rate / shards),
                "--burst-seconds",
                repr(args.burst_seconds),
                "--connect-concurrency",
                str(args.connect_concurrency),
                "--register-concurrency",
                str(args.register_concurrency),
                "--seed",
                str(args.seed + index),
                "--no-docker-stats",
                "--sync-dir",
                sync_dir,
                "--json-out",
                out_file,
            ]
            if args.ws_url:
                cmd += ["--ws-url", args.ws_url]
            if args.origin:
                cmd += ["--origin", args.origin]
            procs.append(await asyncio.create_subprocess_exec(*cmd))

        async def drive_sync() -> None:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 240.0
            while loop.time() < deadline:
                if any(proc.returncode is not None for proc in procs):
                    Path(sync_dir, "abort").write_text("1", encoding="utf-8")
                    return
                if all(
                    os.path.exists(os.path.join(sync_dir, f"ready-{i}")) for i in range(shards)
                ):
                    Path(sync_dir, "go").write_text("1", encoding="utf-8")
                    return
                await asyncio.sleep(0.05)

        sync_task = asyncio.create_task(drive_sync())
        try:
            codes = await asyncio.gather(*(proc.wait() for proc in procs))
        finally:
            sync_task.cancel()
            await asyncio.gather(sync_task, return_exceptions=True)
        if any(code != 0 for code in codes):
            raise RuntimeError(f"shard process exited with codes {codes}")

        children = []
        for out_file in files:
            with open(out_file, encoding="utf-8") as fh:
                children.append(json.load(fh))
        finished_dt = datetime.now(timezone.utc)
        return _aggregate_shards(
            children, args, samples, started_dt, finished_dt, time.perf_counter() - t0, base_run_id
        )
    finally:
        stop.set()
        if sampler_task is not None:
            sampler_task.cancel()
            await asyncio.gather(sampler_task, return_exceptions=True)
        for proc in procs:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
        shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WebSocket load test for the real-time comment wall")
    parser.add_argument("--base-url", default="http://localhost:8088")
    parser.add_argument("--ws-url", default=None)
    parser.add_argument("--origin", default=None)
    parser.add_argument("--cookie-name", default="ww_session")
    parser.add_argument("--connections", type=int, default=1000)
    parser.add_argument("--writers", type=int, default=160)
    parser.add_argument("--observers", type=int, default=20)
    parser.add_argument("--sustained-rate", type=float, default=100.0)
    parser.add_argument("--sustained-seconds", type=float, default=300.0)
    parser.add_argument("--burst-rate", type=float, default=300.0)
    parser.add_argument("--burst-seconds", type=float, default=10.0)
    parser.add_argument("--shards", type=int, default=5)
    parser.add_argument("--shard-index", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--shard-count", type=int, default=1, help=argparse.SUPPRESS)
    parser.add_argument("--sync-dir", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--run-id", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--connect-concurrency", type=int, default=50)
    parser.add_argument("--register-concurrency", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20261216)
    parser.add_argument("--docker-stats", dest="docker_stats", action="store_true", default=True)
    parser.add_argument("--no-docker-stats", dest="docker_stats", action="store_false")
    parser.add_argument("--stats-interval", type=float, default=5.0)
    parser.add_argument("--json-out", default=None)
    return parser.parse_args(argv)


def _set_windows_timer_resolution(ms: int) -> bool:
    """Windows sleeps have ~15.6ms granularity by default, which distorts pacing."""
    if platform.system() != "Windows":
        return False
    try:
        import ctypes

        return ctypes.windll.winmm.timeBeginPeriod(ms) == 0
    except Exception:  # noqa: BLE001
        return False


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    shard_index = args.shard_index
    if args.shards > 1 and shard_index is None:
        summary = asyncio.run(run_sharded(args))
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        print("\n=== loadtest summary ===")
        print(text)
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        return 0

    timer_raised = _set_windows_timer_resolution(1)
    try:
        summary = asyncio.run(run(args))
    finally:
        if timer_raised:
            try:
                import ctypes

                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:  # noqa: BLE001
                pass

    if shard_index is not None:
        # Child shard: keep raw samples for the orchestrator, print a short status.
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False)
        print(
            f"[loadtest] [shard {shard_index + 1}/{args.shard_count}] summary written "
            f"(sustained ok={summary['phases']['sustained']['ok']}, burst ok={summary['phases']['burst']['ok']})",
            flush=True,
        )
        return 0

    summary.pop("_raw", None)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print("\n=== loadtest summary ===")
    print(text)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
