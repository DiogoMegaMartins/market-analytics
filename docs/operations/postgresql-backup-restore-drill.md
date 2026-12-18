# PostgreSQL backup/restore drill evidence

## Purpose and safety boundary

This drill validates PostgreSQL custom-format archive creation, archive readability, manifest/hash verification, destructive restore into a pre-created disposable target, and row-level recovery. It is not a production restore and does not prove that a hosted backup bucket, encryption key custody, network path, or production recovery environment is ready.

The GitHub Actions workflow runs only against its ephemeral PostgreSQL 16 service. The script additionally requires `BACKUP_RESTORE_DRILL_ALLOW_DESTRUCTIVE=YES`, exact disposable database names, and loopback host/port validation. Never point these scripts at Neon, a shared integration database, or production.

## What the automated drill proves

`scripts/test-backup-restore.sh`:

1. Creates dedicated source and restore databases on loopback PostgreSQL.
2. Inserts a small deterministic fixture and a stale row in the restore target.
3. Runs `scripts/backup-postgres.sh` and verifies the custom archive, manifest, byte size, format, and SHA-256 digest.
4. Runs `scripts/restore-postgres.sh` with explicit host/database confirmation and destructive opt-in.
5. Verifies restored fixture rows and confirms the stale target row was removed.
6. Drops only the two explicitly named disposable databases and removes its temporary archive directory.

The CI drill currently uses an unencrypted test archive because it runs with `APP_ENV=test` and no encryption recipient. Production-mode backup execution refuses to proceed unless `BACKUP_ENCRYPTION_RECIPIENT` is configured; encryption/decryption uses `age`.

## Retention and storage limitations

- `BACKUP_RETENTION_DAYS` defaults to 14. The local cleanup removes matching archives and manifests older than the configured day threshold. This is local filesystem retention, not an immutable/off-site retention policy.
- The backup script writes a manifest with UTC creation time, archive name, SHA-256, size, format, and `pg_dump` version.
- The restore script checks the manifest digest and `pg_restore --list` before applying the archive.
- The scripts do not upload archives to object storage, enforce object lock, replicate across regions, rotate encryption recipients, or prove that decryption credentials are recoverable. Those controls must be designed and tested for the selected hosting/storage platform.
- Keep the age recipient public key in the backup job's secret/configuration store and the private identity in a separately controlled recovery vault. Never commit either key to the repository.

## Evidence to record for each successful run

Record the following in the beta-readiness issue or a dated evidence report:

- workflow run URL, commit SHA, runner OS, PostgreSQL server version and `pg_dump`/`pg_restore` client versions;
- archive and manifest verification result;
- backup duration and restore duration (from job step timestamps or explicit timing instrumentation);
- tested backup size and fixture row verification;
- measured RPO/RTO, with the measurement method and workload assumptions;
- whether encryption/decryption was exercised, and which storage/retention controls remain external.

The current script verifies correctness but does not itself measure backup/restore durations or establish a production RPO/RTO. Do not mark the operational recovery work item complete until measured values and the intended hosting/storage controls are documented.
