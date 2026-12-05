from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "pg-uri-to-env.py"


def run_parser(tmp_path: Path, query: str) -> subprocess.CompletedProcess[bytes]:
    passfile = tmp_path / "pgpass"
    url = f"postgresql+asyncpg://backup:secret@db.example.test:5432/market_analytics?{query}"
    return subprocess.run(
        [sys.executable, str(SCRIPT), url, str(passfile)],
        check=False,
        capture_output=True,
    )


@pytest.mark.parametrize("query", ["ssl=require", "sslmode=require"])
def test_ssl_url_parameter_is_exported_as_libpq_sslmode(tmp_path: Path, query: str) -> None:
    result = run_parser(tmp_path, query)

    assert result.returncode == 0, result.stderr.decode()
    values = result.stdout.split(b"\0")
    assert values[:5] == [
        b"db.example.test",
        b"5432",
        b"backup",
        b"market_analytics",
        b"require",
    ]
    assert (tmp_path / "pgpass").read_text(encoding="utf-8").endswith(":secret\n")
    assert os.stat(tmp_path / "pgpass").st_mode & 0o777 == 0o600


def test_conflicting_ssl_parameters_are_rejected(tmp_path: Path) -> None:
    result = run_parser(tmp_path, "ssl=require&sslmode=disable")

    assert result.returncode != 0
    assert b"Conflicting PostgreSQL ssl" in result.stderr
