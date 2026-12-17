"""Low-cardinality PostgreSQL-backed metrics for the thesis monitoring queue."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.models.thesis_monitoring_job import ThesisMonitoringJob
from app.models.thesis_notification_outbox import ThesisNotificationOutbox
from app.platform.database.session import get_session_factory

_QUEUE_STATES = ("PENDING", "PROCESSING", "RETRY", "COMPLETED", "DEAD")


def _render_queue_snapshot(
    counts: dict[str, int],
    *,
    oldest_ready_age_seconds: float,
    expired_leases: int,
    database_up: bool,
    outbox_counts: dict[str, int] | None = None,
    oldest_outbox_age_seconds: float = 0,
    expired_outbox_leases: int = 0,
) -> str:
    """Render a stable metric set; never attach tenant, thesis, user or job labels."""
    lines = [
        "# HELP market_analytics_monitoring_queue_database_up Whether queue metrics could be read.",
        "# TYPE market_analytics_monitoring_queue_database_up gauge",
        f"market_analytics_monitoring_queue_database_up {1 if database_up else 0}",
        "# HELP market_analytics_monitoring_queue_jobs Number of jobs by lifecycle state.",
        "# TYPE market_analytics_monitoring_queue_jobs gauge",
    ]
    for state in _QUEUE_STATES:
        lines.append(
            f'market_analytics_monitoring_queue_jobs{{state="{state.lower()}"}} '
            f"{max(0, int(counts.get(state, 0)))}"
        )
    lines.extend([
        "# HELP market_analytics_monitoring_queue_oldest_ready_age_seconds Age of the oldest due pending or retry job.",
        "# TYPE market_analytics_monitoring_queue_oldest_ready_age_seconds gauge",
        (
            "market_analytics_monitoring_queue_oldest_ready_age_seconds "
            f"{max(0.0, oldest_ready_age_seconds):.3f}"
        ),
        "# HELP market_analytics_monitoring_queue_expired_leases Number of processing jobs with expired leases.",
        "# TYPE market_analytics_monitoring_queue_expired_leases gauge",
        f"market_analytics_monitoring_queue_expired_leases {max(0, int(expired_leases))}",
    ])
    lines.extend([
        "# HELP market_analytics_notification_outbox_jobs Number of notification outbox items by lifecycle state.",
        "# TYPE market_analytics_notification_outbox_jobs gauge",
    ])
    for state in ("PENDING", "PROCESSING", "RETRY", "SENT", "FAILED"):
        lines.append(
            f'market_analytics_notification_outbox_jobs{{state="{state.lower()}"}} '
            f"{max(0, int((outbox_counts or {}).get(state, 0)))}"
        )
    lines.extend([
        "# HELP market_analytics_notification_outbox_oldest_ready_age_seconds Age of the oldest due notification outbox item.",
        "# TYPE market_analytics_notification_outbox_oldest_ready_age_seconds gauge",
        f"market_analytics_notification_outbox_oldest_ready_age_seconds {max(0.0, oldest_outbox_age_seconds):.3f}",
        "# HELP market_analytics_notification_outbox_expired_leases Number of notification outbox items with expired leases.",
        "# TYPE market_analytics_notification_outbox_expired_leases gauge",
        f"market_analytics_notification_outbox_expired_leases {max(0, int(expired_outbox_leases))}",
    ])
    return "\\n".join(lines) + "\\n"


async def render_monitoring_queue_metrics() -> str:
    """Read global queue health using aggregate queries with fixed-cardinality labels."""
    try:
        factory = get_session_factory()
        async with factory() as session:
            rows = await session.execute(
                select(ThesisMonitoringJob.status, func.count())
                .group_by(ThesisMonitoringJob.status)
            )
            counts = {str(status): int(count) for status, count in rows}
            oldest_age = await session.scalar(
                select(func.extract(
                    "epoch",
                    func.now() - func.min(ThesisMonitoringJob.created_at),
                )).where(
                    ThesisMonitoringJob.status.in_(("PENDING", "RETRY")),
                    ThesisMonitoringJob.available_at <= func.now(),
                )
            )
            outbox_rows = await session.execute(
                select(ThesisNotificationOutbox.status, func.count())
                .group_by(ThesisNotificationOutbox.status)
            )
            outbox_counts = {str(status): int(count) for status, count in outbox_rows}
            oldest_outbox_age = await session.scalar(
                select(func.extract(
                    "epoch", func.now() - func.min(ThesisNotificationOutbox.created_at),
                )).where(
                    ThesisNotificationOutbox.status.in_(("PENDING", "RETRY")),
                    ThesisNotificationOutbox.available_at <= func.now(),
                )
            )
            expired_outbox_leases = await session.scalar(
                select(func.count()).select_from(ThesisNotificationOutbox).where(
                    ThesisNotificationOutbox.status == "PROCESSING",
                    ThesisNotificationOutbox.lease_expires_at <= func.now(),
                )
            )
            expired_leases = await session.scalar(
                select(func.count()).select_from(ThesisMonitoringJob).where(
                    ThesisMonitoringJob.status == "PROCESSING",
                    ThesisMonitoringJob.lease_expires_at <= func.now(),
                )
            )
        return _render_queue_snapshot(
            counts,
            oldest_ready_age_seconds=float(oldest_age or 0),
            expired_leases=int(expired_leases or 0),
            database_up=True,
            outbox_counts=outbox_counts,
            oldest_outbox_age_seconds=float(oldest_outbox_age or 0),
            expired_outbox_leases=int(expired_outbox_leases or 0),
        )
    except SQLAlchemyError:
        # Keep the main metrics endpoint useful during database incidents.
        return _render_queue_snapshot(
            {},
            oldest_ready_age_seconds=0,
            expired_leases=0,
            database_up=False,
        )
