"""Bounded authenticated API load probe for disposable CI PostgreSQL only."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from urllib.parse import unquote, urlsplit

import asyncpg
import httpx

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is required")
    return value


def percentile(values: list[float], percent: int) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (percent * len(ordered) + 99) // 100 - 1))
    return ordered[index]


async def main() -> None:
    if required("APP_ENV").lower() != "test":
        raise SystemExit("Refusing load probe unless APP_ENV=test")
    if required("MA_LOAD_TEST_ALLOW") != "YES":
        raise SystemExit("Set MA_LOAD_TEST_ALLOW=YES for disposable CI load probe")

    api_url = required("API_BASE_URL")
    api = urlsplit(api_url)
    if api.scheme != "http" or api.hostname not in LOOPBACK:
        raise SystemExit("Refusing load probe against a non-loopback API URL")

    db_url = required("TEST_DATABASE_URL")
    db = urlsplit(db_url)
    if (
        db.scheme not in {"postgresql+asyncpg", "postgresql", "postgres"}
        or db.hostname not in LOOPBACK
    ):
        raise SystemExit("Refusing load probe against a non-loopback TEST_DATABASE_URL")

    app_db = urlsplit(required("DATABASE_URL"))
    if (
        app_db.scheme not in {"postgresql+asyncpg", "postgresql", "postgres"}
        or app_db.hostname not in LOOPBACK
        or app_db.hostname != db.hostname
        or (app_db.port or 5432) != (db.port or 5432)
        or app_db.path != db.path
    ):
        raise SystemExit("DATABASE_URL must target the same loopback test database")

    concurrency = int(os.getenv("MA_LOAD_TEST_CONCURRENCY", "5"))
    request_count = int(os.getenv("MA_LOAD_TEST_REQUESTS", "60"))
    pool_size = int(os.getenv("DATABASE_POOL_SIZE", "5"))
    max_overflow = int(os.getenv("DATABASE_MAX_OVERFLOW", "10"))
    if not 1 <= concurrency <= 20 or not concurrency <= request_count <= 200:
        raise SystemExit("Load probe is bounded to concurrency 1-20 and requests concurrency-200")
    if pool_size < 1 or max_overflow < 0:
        raise SystemExit("Invalid configured database pool bounds")

    username = unquote(db.username or "")
    password = unquote(db.password or "")
    database = unquote(db.path.lstrip("/"))
    if not username or not database:
        raise SystemExit("TEST_DATABASE_URL must include a local test role and database")

    observer = await asyncpg.connect(
        host=db.hostname,
        port=db.port or 5432,
        user=username,
        password=password,
        database=database,
        server_settings={"application_name": "ma-load-observer"},
    )
    latencies: list[float] = []
    statuses: dict[str, int] = {}
    peak_total = 0
    peak_active = 0
    finished = asyncio.Event()
    pool_cap = pool_size + max_overflow

    async with httpx.AsyncClient(
        base_url=api_url.rstrip("/"),
        timeout=15.0,
        limits=httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency),
    ) as client:
        login = await client.post(
            "/auth/token",
            json={
                "email": required("MA_ACCEPTANCE_EMAIL"),
                "password": required("MA_ACCEPTANCE_PASSWORD"),
            },
        )
        if login.status_code != 200:
            await observer.close()
            raise SystemExit(f"Disposable CI login failed with HTTP {login.status_code}")

        async def sample_pool() -> None:
            nonlocal peak_total, peak_active
            while not finished.is_set():
                row = await observer.fetchrow(
                    """
                    SELECT
                        count(*) FILTER (
                            WHERE application_name IS DISTINCT FROM 'ma-load-observer'
                        ) AS total,
                        count(*) FILTER (
                            WHERE state = 'active'
                              AND application_name IS DISTINCT FROM 'ma-load-observer'
                        ) AS active
                    FROM pg_stat_activity
                    WHERE datname = current_database() AND usename = current_user
                    """
                )
                peak_total = max(peak_total, int(row["total"] or 0))
                peak_active = max(peak_active, int(row["active"] or 0))
                await asyncio.sleep(0.02)

        async def request_one() -> None:
            started = time.perf_counter()
            try:
                response = await client.get("/auth/me")
                statuses[str(response.status_code)] = statuses.get(str(response.status_code), 0) + 1
                if response.status_code != 200:
                    return
            except httpx.HTTPError as exc:
                key = f"transport_error:{type(exc).__name__}"
                statuses[key] = statuses.get(key, 0) + 1
                return
            latencies.append((time.perf_counter() - started) * 1000)

        monitor = asyncio.create_task(sample_pool())
        started = time.perf_counter()
        semaphore = asyncio.Semaphore(concurrency)

        async def bounded_request() -> None:
            async with semaphore:
                await request_one()

        await asyncio.gather(*(bounded_request() for _ in range(request_count)))
        elapsed = time.perf_counter() - started
        finished.set()
        await monitor

    await observer.close()
    successful = len(latencies)
    errors = request_count - successful
    report = {
        "environment": "disposable-loopback-postgresql",
        "api_path": "/auth/me",
        "concurrency": concurrency,
        "requests": request_count,
        "successful": successful,
        "errors": errors,
        "error_rate_percent": round(errors * 100 / request_count, 2),
        "status_counts": statuses,
        "elapsed_seconds": round(elapsed, 3),
        "throughput_requests_per_second": round(successful / elapsed, 2) if elapsed else 0,
        "latency_ms": {
            "p50": round(percentile(latencies, 50), 2) if latencies else None,
            "p95": round(percentile(latencies, 95), 2) if latencies else None,
            "p99": round(percentile(latencies, 99), 2) if latencies else None,
        },
        "database_pool": {
            "configured_size": pool_size,
            "configured_max_overflow": max_overflow,
            "connection_capacity": pool_cap,
            "peak_observed_backend_connections": peak_total,
            "peak_observed_active_backend_connections": peak_active,
            "peak_connection_capacity_percent": round(peak_total * 100 / pool_cap, 2),
            "measurement_note": (
                "pg_stat_activity sampled every 20ms; connection footprint proxy, "
                "not exact SQLAlchemy checked-out count"
            ),
        },
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if errors:
        raise SystemExit("Bounded load probe recorded HTTP or transport errors")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
