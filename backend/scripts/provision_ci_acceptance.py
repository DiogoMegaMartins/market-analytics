"""Provision isolated, disposable API acceptance identities in the CI PostgreSQL database."""
from __future__ import annotations

import asyncio
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.auth import CompanyMembership, User
from app.models.identity import Company
from app.services.auth.security import hash_password


async def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    email = f"ci-acceptance-{uuid4().hex}@example.test"
    password = secrets.token_urlsafe(32)
    now = datetime.now(UTC)

    engine = create_async_engine(database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            own_company = Company(legal_name=f"CI acceptance own tenant {uuid4()}")
            foreign_company = Company(legal_name=f"CI acceptance foreign tenant {uuid4()}")
            user = User(
                email=email,
                password_hash=hash_password(password),
                display_name="Disposable CI Acceptance User",
                created_at=now,
            )
            session.add_all([own_company, foreign_company, user])
            await session.flush()
            session.add(CompanyMembership(
                user_id=user.id,
                company_id=own_company.id,
                role="ANALYST",
                created_at=now,
            ))
            await session.commit()

            env_file = os.environ.get("GITHUB_ENV")
            if not env_file:
                raise RuntimeError("GITHUB_ENV is required; refusing to print test credentials")
            with Path(env_file).open("a", encoding="utf-8") as handle:
                handle.write(f"MA_ACCEPTANCE_EMAIL={email}\n")
                handle.write(f"MA_ACCEPTANCE_PASSWORD={password}\n")
                handle.write(f"MA_ACCEPTANCE_FOREIGN_COMPANY_ID={foreign_company.id}\n")
            print("Provisioned a disposable CI user, member company, and foreign company.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
