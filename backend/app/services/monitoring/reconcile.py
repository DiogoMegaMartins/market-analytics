"""Bounded, company-scoped thesis monitoring reconciliation command.

Examples:
  python -m app.services.monitoring.reconcile --company-id <UUID> --limit 100
  python -m app.services.monitoring.reconcile --company-id <UUID> --all-pages --limit 500
"""
from __future__ import annotations

import argparse
import asyncio
import json
from uuid import UUID

from app.platform.database.session import dispose_database, get_session_factory
from app.services.monitoring.reconciliation import reconcile_company_monitoring_jobs


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile thesis monitoring jobs for one company.",
    )
    parser.add_argument("--company-id", required=True, type=UUID)
    parser.add_argument("--metric-run-id", type=UUID, default=None)
    parser.add_argument("--after-thesis-id", type=UUID, default=None)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument(
        "--all-pages",
        action="store_true",
        help="Process successive bounded pages in one invocation, pinning one metric run.",
    )
    parser.add_argument(
        "--max-batches",
        type=int,
        default=100,
        help="Maximum pages when --all-pages is set (1..1000).",
    )
    args = parser.parse_args(argv)
    if args.limit < 1 or args.limit > 500:
        parser.error("--limit must be between 1 and 500")
    if args.max_batches < 1 or args.max_batches > 1000:
        parser.error("--max-batches must be between 1 and 1000")
    return args


async def _execute(args: argparse.Namespace) -> dict:
    """Commit each page independently and keep one metric-run snapshot throughout."""
    factory = get_session_factory()
    cursor = args.after_thesis_id
    metric_run_id = args.metric_run_id
    max_batches = args.max_batches if args.all_pages else 1
    total_scanned = 0
    total_enqueued = 0
    batches = 0
    last_result: dict = {}

    for _ in range(max_batches):
        async with factory() as session, session.begin():
            result = await reconcile_company_monitoring_jobs(
                session,
                company_id=args.company_id,
                metric_run_id=metric_run_id,
                after_thesis_id=cursor,
                limit=args.limit,
            )
        last_result = result
        batches += 1
        total_scanned += int(result["theses_scanned"])
        total_enqueued += int(result["jobs_enqueued"])
        if metric_run_id is None and result["metric_run_id"] is not None:
            metric_run_id = UUID(result["metric_run_id"])
        next_cursor = result["next_after_thesis_id"]
        cursor = UUID(next_cursor) if next_cursor is not None else None
        if cursor is None:
            break

    if not args.all_pages:
        return last_result

    return {
        "company_id": str(args.company_id),
        "metric_run_id": str(metric_run_id) if metric_run_id else None,
        "batches": batches,
        "theses_scanned": total_scanned,
        "jobs_enqueued": total_enqueued,
        "next_after_thesis_id": str(cursor) if cursor else None,
        "complete": cursor is None,
    }


async def _main() -> None:
    args = _parse_args()
    try:
        result = await _execute(args)
        print(json.dumps(result, sort_keys=True))
    finally:
        await dispose_database()


if __name__ == "__main__":
    asyncio.run(_main())
