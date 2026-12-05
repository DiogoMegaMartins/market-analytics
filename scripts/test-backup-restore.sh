#!/usr/bin/env bash
# End-to-end backup/restore drill against disposable local PostgreSQL databases.
set -Eeuo pipefail

: "${DATABASE_URL:?DATABASE_URL must point to the disposable source database}"
: "${RESTORE_DATABASE_URL:?RESTORE_DATABASE_URL must point to the disposable restore database}"
: "${BACKUP_DIR:?BACKUP_DIR must point to a temporary directory}"
: "${BACKUP_RESTORE_DRILL_ALLOW_DESTRUCTIVE:?Set BACKUP_RESTORE_DRILL_ALLOW_DESTRUCTIVE=YES to authorize disposable database creation/drop}"
[[ "$BACKUP_RESTORE_DRILL_ALLOW_DESTRUCTIVE" == "YES" ]] || {
  echo "Disposable database creation/drop was not explicitly authorized" >&2
  exit 1
}

command -v createdb >/dev/null || { echo "createdb is required" >&2; exit 1; }
command -v dropdb >/dev/null || { echo "dropdb is required" >&2; exit 1; }
command -v psql >/dev/null || { echo "psql is required" >&2; exit 1; }
command -v pg_dump >/dev/null || { echo "pg_dump is required" >&2; exit 1; }
command -v pg_restore >/dev/null || { echo "pg_restore is required" >&2; exit 1; }

# Validate both URLs before issuing any destructive database command. Only loopback
# PostgreSQL is accepted; production/remote endpoints are rejected.
DB_HOST="${PGHOST:-127.0.0.1}"
DB_PORT="${PGPORT:-5432}"
SOURCE_DB="ma_backup_drill_source"
TARGET_DB="ma_backup_drill_restore"
mapfile -d '' -t URL_CONFIG < <(python - "$DATABASE_URL" "$RESTORE_DATABASE_URL" "$DB_HOST" "$DB_PORT" "$SOURCE_DB" "$TARGET_DB" <<'PY'
import sys
from urllib.parse import unquote, urlsplit

source_url, target_url, expected_host, expected_port, source_db, target_db = sys.argv[1:]
source, target = urlsplit(source_url), urlsplit(target_url)
allowed_hosts = {"127.0.0.1", "localhost", "::1"}
if source.scheme not in {"postgres", "postgresql"} or target.scheme not in {"postgres", "postgresql"}:
    raise SystemExit("Drill URLs must use plain PostgreSQL schemes")
if source.hostname not in allowed_hosts or target.hostname not in allowed_hosts:
    raise SystemExit("Refusing backup/restore drill against a non-loopback host")
if source.hostname != expected_host or target.hostname != expected_host:
    raise SystemExit("Drill URL host does not match the configured loopback host")
if str(source.port or 5432) != expected_port or str(target.port or 5432) != expected_port:
    raise SystemExit("Drill URL port does not match the configured port")
if unquote(source.path.lstrip("/")) != source_db or unquote(target.path.lstrip("/")) != target_db:
    raise SystemExit("Drill URL database names do not match the disposable database names")
if (source.username, source.password) != (target.username, target.password):
    raise SystemExit("Source and restore drill URLs must use the same credentials")
if not source.username or source.password is None:
    raise SystemExit("Drill URLs must include explicit local test credentials")
for value in (unquote(source.username), unquote(source.password)):
    sys.stdout.buffer.write(value.encode() + b"\0")
PY
)
DB_USER="${URL_CONFIG[0]}"
export PGPASSWORD="${URL_CONFIG[1]}"
[[ "$DB_USER" =~ ^[a-zA-Z0-9_]+$ ]] || { echo "Invalid drill database role" >&2; exit 1; }
export APP_ENV=test
BACKUP_ROOT="$BACKUP_DIR"
mkdir -p "$BACKUP_ROOT"
chmod 700 "$BACKUP_ROOT"
BACKUP_DIR="$(mktemp -d "${BACKUP_ROOT%/}/backup-drill.XXXXXX")"
export BACKUP_DIR

cleanup() {
  dropdb --if-exists --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$SOURCE_DB" >/dev/null 2>&1 || true
  dropdb --if-exists --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$TARGET_DB" >/dev/null 2>&1 || true
  rm -rf "$BACKUP_DIR"
}
trap cleanup EXIT

dropdb --if-exists --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$SOURCE_DB"
dropdb --if-exists --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$TARGET_DB"
createdb --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$SOURCE_DB"
createdb --host="$DB_HOST" --port="$DB_PORT" --username="$DB_USER" "$TARGET_DB"

SOURCE_URL="postgresql://$DB_USER:$PGPASSWORD@$DB_HOST:$DB_PORT/$SOURCE_DB"
TARGET_URL="postgresql://$DB_USER:$PGPASSWORD@$DB_HOST:$DB_PORT/$TARGET_DB"
export DATABASE_URL="$SOURCE_URL"
export RESTORE_DATABASE_URL="$TARGET_URL"

psql "$SOURCE_URL" -v ON_ERROR_STOP=1 <<'SQL'
CREATE TABLE backup_drill_records (
  id integer PRIMARY KEY,
  payload text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO backup_drill_records (id, payload) VALUES
  (1, 'restore-drill-alpha'),
  (2, 'restore-drill-beta'),
  (3, 'restore-drill-gamma');
SQL

# Prove --clean replaces an existing copy of an object present in the archive.
psql "$TARGET_URL" -v ON_ERROR_STOP=1 <<'SQL'
CREATE TABLE backup_drill_records (
  id integer PRIMARY KEY,
  payload text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO backup_drill_records (id, payload) VALUES (99, 'stale-target-row');
SQL

BACKUP_OUTPUT="$(bash scripts/backup-postgres.sh)"
printf '%s\n' "$BACKUP_OUTPUT"
BACKUP_FILE="$(printf '%s\n' "$BACKUP_OUTPUT" | sed -n 's/^Backup created: //p' | head -1)"
[[ -n "$BACKUP_FILE" && -f "$BACKUP_FILE" ]] || {
  echo "Backup script did not report an existing archive" >&2
  exit 1
}
MANIFEST="${BACKUP_FILE%.dump*}.manifest.json"
[[ -f "$MANIFEST" ]] || { echo "Backup manifest was not created" >&2; exit 1; }

python - "$BACKUP_FILE" "$MANIFEST" <<'PY'
import hashlib
import json
import os
import sys

archive, manifest_path = sys.argv[1:]
with open(manifest_path, encoding="utf-8") as handle:
    manifest = json.load(handle)
with open(archive, "rb") as handle:
    digest = hashlib.sha256(handle.read()).hexdigest()
assert manifest["file"] == os.path.basename(archive)
assert manifest["sha256"] == digest
assert manifest["size_bytes"] == os.path.getsize(archive)
assert manifest["format"] == "postgresql-custom"
print("Backup manifest and SHA-256 verified.")
PY

export BACKUP_FILE
export RESTORE_CONFIRM_DATABASE="$TARGET_DB"
export RESTORE_CONFIRM_HOST="$DB_HOST"
export ALLOW_DESTRUCTIVE_RESTORE=YES
bash scripts/restore-postgres.sh

psql "$TARGET_URL" -v ON_ERROR_STOP=1 -At <<'SQL' > "$BACKUP_DIR/restored-records.txt"
SELECT id || ':' || payload
FROM backup_drill_records
ORDER BY id;
SQL
EXPECTED="$(printf '1:restore-drill-alpha\n2:restore-drill-beta\n3:restore-drill-gamma')"
ACTUAL="$(cat "$BACKUP_DIR/restored-records.txt")"
[[ "$ACTUAL" == "$EXPECTED" ]] || {
  echo "Restored rows differ from the source database" >&2
  printf 'Expected:\n%s\nActual:\n%s\n' "$EXPECTED" "$ACTUAL" >&2
  exit 1
}
if psql "$TARGET_URL" -v ON_ERROR_STOP=1 -Atqc "SELECT count(*) = 3 AND count(*) FILTER (WHERE id = 99) = 0 FROM backup_drill_records" | grep -qx t; then
  echo "Pre-existing target table was correctly replaced; stale row is absent."
else
  echo "Restore did not replace the pre-existing target table contents." >&2
  exit 1
fi

echo "PASS: PostgreSQL backup, manifest/hash validation, destructive restore and restored-row verification."
