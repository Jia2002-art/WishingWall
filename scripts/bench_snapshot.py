#!/usr/bin/env python3
"""Snapshot benchmark: insert N cards and time ``GET /api/cards``.

Verifies the SPEC §5.5 target "5,000 张活跃卡片，快照加载 P95 < 1s" against a
running compose stack. Uses the docker CLI to seed/clean MySQL directly (no
HTTP write path, no rate limits) and HTTP for the measurements, so the number
includes SQL + serialization + Nginx + JSON transfer.

Usage:
    python scripts/bench_snapshot.py                 # 5,000 cards, 20 rounds
    python scripts/bench_snapshot.py --cards 5000 --rounds 20 --json-out snapshot.json
    python scripts/bench_snapshot.py --keep          # leave bench rows for inspection
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

CARD_PREFIX = "bench-"
BASE_DEFAULT = "http://localhost:8088"
MYSQL_DATABASE = "wishingwall"


def mysql_exec(sql: str, *, capture: bool = False) -> str:
    cmd = [
        "docker", "compose", "exec", "-T", "mysql", "sh", "-c",
        'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot --default-character-set=utf8mb4 '
        + ("-N -B " if capture else "")
        + f'"{MYSQL_DATABASE}"',
    ]
    proc = subprocess.run(
        cmd, input=sql.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mysql failed: {proc.stderr.decode('utf-8', 'replace')[-800:]}")
    return proc.stdout.decode("utf-8", "replace") if capture else ""


def sql_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def build_insert_sql(author_id: int, count: int, start: datetime) -> list[str]:
    statements: list[str] = []
    chunk = 500
    for base in range(0, count, chunk):
        rows: list[str] = []
        for i in range(base, min(base + chunk, count)):
            card_id = f"{CARD_PREFIX}{i:06d}"
            body = (
                f"<p>快照压测示例心愿 #{i}：愿你今天也有好事发生，保持热爱，奔赴山海。</p>"
                if i % 3
                else f"<p>快照压测示例心愿 #{i}：<b>加油</b>！<i>保持好奇</i>。</p>"
            )
            text = f"快照压测示例心愿 #{i}：愿你今天也有好事发生，保持热爱，奔赴山海。"
            x = 60 + (i * 37) % 1200
            y = 60 + (i * 53) % 720
            rotation = round(((i * 17) % 9 - 4) * 0.8, 2)
            emotion = ("positive", "neutral", "negative")[i % 3]
            score = round((0.6 if i % 3 == 0 else -0.6 if i % 3 == 2 else 0.0) + (i % 5) * 0.01, 2)
            created = (start + timedelta(seconds=i * 7)).strftime("%Y-%m-%d %H:%M:%S")
            rows.append(
                f"('{card_id}',{author_id},'{sql_escape(body)}','{sql_escape(text)}',"
                f"{x},{y},{rotation},'{emotion}',{score},'{created}','{created}')"
            )
        statements.append(
            "INSERT INTO cards (id, author_id, content_html, content_text, x, y, rotation, "
            "emotion, emotion_score, created_at, updated_at) VALUES " + ",".join(rows) + ";"
        )
    return statements


def cleanup(card_ids: list[str] | None = None) -> None:
    if card_ids:
        for i in range(0, len(card_ids), 500):
            batch = ",".join(f"'{cid}'" for cid in card_ids[i:i + 500])
            mysql_exec(f"DELETE FROM cards WHERE id IN ({batch});")
    else:
        mysql_exec(f"DELETE FROM cards WHERE id LIKE '{CARD_PREFIX}%';")


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    idx = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * pct / 100.0) - 1))
    return ordered[idx]


def timed_get(url: str, cookie: str | None = None) -> tuple[float, int, int]:
    req = urllib.request.Request(url)
    if cookie:
        req.add_header("Cookie", cookie)
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
        status = resp.status
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return elapsed_ms, status, len(body)


def measure(base: str, rounds: int, cookie: str | None) -> dict:
    url = f"{base}/api/cards"
    for _ in range(2):
        timed_get(url, cookie)
    samples: list[float] = []
    size = 0
    status = 0
    for _ in range(rounds):
        elapsed, status, size = timed_get(url, cookie)
        samples.append(elapsed)
    samples.sort()
    return {
        "rounds": rounds,
        "status": status,
        "payloadBytes": size,
        "minMs": round(samples[0], 1),
        "p50Ms": round(percentile(samples, 50), 1),
        "p95Ms": round(percentile(samples, 95), 1),
        "maxMs": round(samples[-1], 1),
    }


def login(base: str, username: str, password: str) -> str | None:
    req = urllib.request.Request(
        f"{base}/api/auth/login",
        data=json.dumps({"username": username, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            for header in resp.headers.get_all("Set-Cookie") or []:
                first = header.split(";", 1)[0]
                if first.startswith("ww_session="):
                    return first
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        print(f"[bench] login skipped: {exc}", file=sys.stderr)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cards", type=int, default=5000, help="number of bench cards to insert")
    parser.add_argument("--rounds", type=int, default=20, help="timed requests per profile")
    parser.add_argument("--base-url", default=BASE_DEFAULT)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--keep", action="store_true", help="leave benchmark rows in MySQL")
    parser.add_argument("--author-id", type=int, default=None, help="existing user id used as author")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    author_id = args.author_id
    username = None
    if author_id is None:
        row = mysql_exec(
            "SELECT id, username FROM users ORDER BY id LIMIT 1;", capture=True
        ).strip()
        if not row:
            print("[bench] no users found; run reset_demo.sh first", file=sys.stderr)
            return 1
        parts = row.split("\t")
        author_id = int(parts[0])
        username = parts[1] if len(parts) > 1 else None

    created_ids = [f"{CARD_PREFIX}{i:06d}" for i in range(args.cards)]
    start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
    try:
        cleanup()
        for statement in build_insert_sql(author_id, args.cards, start):
            mysql_exec(statement)
        total = mysql_exec("SELECT COUNT(*) FROM cards;", capture=True).strip()

        cookie = None
        if username:
            cookie = login(base, username, "demo123456")
        guest = measure(base, args.rounds, None)
        authed = measure(base, args.rounds, cookie) if cookie else None

        result = {
            "baseUrl": base,
            "cardsInDb": int(total or 0),
            "benchCards": args.cards,
            "collection": "cards",
            "guest": guest,
            "authenticated": authed,
            "measuredAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump(result, fh, ensure_ascii=False, indent=2)
    finally:
        if not args.keep:
            cleanup(created_ids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
