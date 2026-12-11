"""One-shot, company-scoped thesis monitoring reconciliation command.

Example:
  python -m app.services.monitoring.reconcile --company-id <UUID> --limit 100
"""
from __future__ import annotations

import argparse
import asyncio
import json
from uuid import UUID

from app.platform.database.session import dispose_database, get_session_factory
from app.services.monitoring.reconciliation import reconcile_company_monitoring_jobs


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reconcile thesis monitoring jobs for one company.")
    parser.add_argument("--company-id", required=True, type=UUID)
    parser.add_argument("--metric-run-id", type=UUID, default=None)
    parser.add_argument("--after-thesis-id", type=UUID, default=None)
    parser.add_argument("--limit", type=int, default=100)
    return parser.parse_args()


async def _main() -> None:
    args = _parse_args()
    factory = get_session_factory()
    try:
        async with factory() as session, session.begin():
            result = await reconcile_company_monitoring_jobs(
                session,
                company_id=args.company_id,
                metric_run_id=args.metric_run_id,
                after_thesis_id=args.after_thesis_id,
                limit=args.limit,
            )
        print(json.dumps(result, sort_keys=True))
    finally:
        await dispose_database()


if __name__ == "__main__":
    asyncio.run(_main())
