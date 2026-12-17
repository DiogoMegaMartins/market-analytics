"""Provision isolated, disposable API acceptance identities in the CI PostgreSQL database."""
from __future__ import annotations

import asyncio
import os
import secrets
import shlex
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
            own_company_name = f"CI acceptance own tenant {uuid4()}"
            own_company = Company(legal_name=own_company_name)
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

            # Register the generated credential for log masking. Keep the password
            # out of GITHUB_ENV because Actions prints step environments in logs.
            print(f"::add-mask::{password}")
            runner_temp = Path(os.environ["RUNNER_TEMP"])
            credential_file = runner_temp / f"ma-acceptance-{uuid4().hex}.env"
            credential_file.write_text(
                f"MA_ACCEPTANCE_EMAIL={email}\n"
                f"MA_ACCEPTANCE_PASSWORD={password}\n"
                f"MA_ACCEPTANCE_COMPANY_ID={own_company.id}\n"
                f"MA_ACCEPTANCE_COMPANY_NAME={shlex.quote(own_company_name)}\n"
                f"MA_ACCEPTANCE_FOREIGN_COMPANY_ID={foreign_company.id}\n",
                encoding="utf-8",
            )
            credential_file.chmod(0o600)

            env_file = os.environ.get("GITHUB_ENV")
            if not env_file:
                credential_file.unlink(missing_ok=True)
                raise RuntimeError("GITHUB_ENV is required; refusing to print test credentials")
            with Path(env_file).open("a", encoding="utf-8") as handle:
                handle.write(f"MA_ACCEPTANCE_CREDENTIAL_FILE={credential_file}\n")
            print("Provisioned a disposable CI user, member company, and foreign company.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
