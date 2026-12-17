"""Standalone PostgreSQL thesis-monitoring worker.

Run as a separate process: python -m app.services.monitoring.worker
It is intentionally not started by the API lifespan.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
from uuid import uuid4

from app.platform.database.session import dispose_database, get_session_factory
from app.services.monitoring.job_queue import (
    DEFAULT_LEASE_SECONDS,
    claim_next_monitoring_job,
    complete_monitoring_job,
    fail_monitoring_job,
    renew_monitoring_job_lease,
)
from app.services.monitoring.notification_outbox import process_one_notification
from app.services.monitoring.thesis_monitor import (
    MonitoringJobError,
    process_thesis_monitoring_job,
)

logger = logging.getLogger("app.monitoring.worker")


async def _maintain_job_lease(
    *, job_id, worker_id: str, lease_seconds: int, lost_event: asyncio.Event,
) -> None:
    """Renew the lease in independent short transactions while work is running."""
    interval = max(0.25, lease_seconds / 3)
    factory = get_session_factory()
    while True:
        await asyncio.sleep(interval)
        try:
            async with factory() as session, session.begin():
                renewed = await renew_monitoring_job_lease(
                    session, job_id=job_id, worker_id=worker_id,
                    lease_seconds=lease_seconds,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient database failure is not proof of lease loss. Retry;
            # the guarded renewal will fail once the lease actually expires.
            logger.exception("Could not renew monitoring job lease (job_id=%s)", job_id)
            continue
        if not renewed:
            logger.warning("Monitoring job lease ownership lost (job_id=%s)", job_id)
            lost_event.set()
            return


async def _process_with_lease_heartbeat(
    *, factory, job_id, worker_id: str, lease_seconds: int,
) -> bool:
    """Return False if ownership was lost before the handler finished."""
    lost_event = asyncio.Event()
    heartbeat = asyncio.create_task(_maintain_job_lease(
        job_id=job_id, worker_id=worker_id, lease_seconds=lease_seconds,
        lost_event=lost_event,
    ))
    handler = asyncio.create_task(_run_monitoring_handler(factory, job_id))
    lost_waiter = asyncio.create_task(lost_event.wait())
    try:
        done, _ = await asyncio.wait(
            {handler, lost_waiter}, return_when=asyncio.FIRST_COMPLETED,
        )
        if lost_waiter in done and lost_event.is_set():
            handler.cancel()
            await asyncio.gather(handler, return_exceptions=True)
            return False
        await handler
        return True
    finally:
        heartbeat.cancel()
        lost_waiter.cancel()
        await asyncio.gather(heartbeat, lost_waiter, return_exceptions=True)


async def _run_monitoring_handler(factory, job_id) -> None:
    async with factory() as session, session.begin():
        await process_thesis_monitoring_job(session, job_id)


async def process_one_job(
    *, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Claim, process and finalize one job using separate transactions."""
    factory = get_session_factory()
    async with factory() as session, session.begin():
        job = await claim_next_monitoring_job(
            session, worker_id=worker_id, lease_seconds=lease_seconds,
        )
        job_id = job.id if job is not None else None
    if job_id is None:
        return False

    try:
        lease_held = await _process_with_lease_heartbeat(
            factory=factory, job_id=job_id, worker_id=worker_id,
            lease_seconds=lease_seconds,
        )
        if not lease_held:
            # Do not mark a job failed after ownership has moved to another worker.
            return True
    except Exception as exc:  # noqa: BLE001 - persist safe failures and let the lease recover on DB outages
        error_code = exc.code if isinstance(exc, MonitoringJobError) else type(exc).__name__
        logger.warning("Monitoring job failed (job_id=%s, error_code=%s)", job_id, error_code)
        async with factory() as session, session.begin():
            updated = await fail_monitoring_job(
                session, job_id=job_id, worker_id=worker_id, error_code=error_code,
            )
        if not updated:
            logger.warning("Monitoring job lease lost before failure could be recorded (job_id=%s)", job_id)
        return True

    async with factory() as session, session.begin():
        completed = await complete_monitoring_job(
            session, job_id=job_id, worker_id=worker_id,
        )
    if not completed:
        # The handler transaction is idempotent; an expired lease can be reclaimed
        # and safely replayed by another worker.
        logger.warning("Monitoring job lease lost before completion (job_id=%s)", job_id)
    return True


async def run_worker(
    *, worker_id: str, poll_interval: float = 2.0,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    stop_event: asyncio.Event | None = None,
) -> None:
    if not worker_id or len(worker_id) > 120:
        raise ValueError("worker_id must contain 1..120 characters")
    if poll_interval <= 0:
        raise ValueError("poll_interval must be positive")
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    stop = stop_event or asyncio.Event()
    logger.info("Thesis monitoring worker started (worker_id=%s)", worker_id)
    try:
        while not stop.is_set():
            processed_job = await process_one_job(worker_id=worker_id, lease_seconds=lease_seconds)
            processed_notification = await process_one_notification(worker_id=worker_id)
            if not processed_job and not processed_notification:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=poll_interval)
                except TimeoutError:
                    pass
    finally:
        logger.info("Thesis monitoring worker stopped (worker_id=%s)", worker_id)


async def _main() -> None:
    worker_id = os.getenv(
        "THESIS_MONITORING_WORKER_ID",
        f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:12]}",
    )
    poll_interval = float(os.getenv("THESIS_MONITORING_POLL_SECONDS", "2"))
    lease_seconds = int(os.getenv("THESIS_MONITORING_LEASE_SECONDS", str(DEFAULT_LEASE_SECONDS)))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        await run_worker(
            worker_id=worker_id, poll_interval=poll_interval,
            lease_seconds=lease_seconds, stop_event=stop,
        )
    finally:
        await dispose_database()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    asyncio.run(_main())
