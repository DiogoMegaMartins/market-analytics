import pytest

from app.services.monitoring.job_queue import (
    claim_next_monitoring_job,
    enqueue_monitoring_job,
    fail_monitoring_job,
    sanitize_monitoring_error_code,
)


def test_monitoring_queue_rejects_invalid_idempotency_key_before_database_access():
    with pytest.raises(ValueError, match="idempotency_key"):
        import asyncio

        asyncio.run(
            enqueue_monitoring_job(
                None,
                company_id=None,
                thesis_id=None,
                version_id=None,
                idempotency_key="",
            )
        )


def test_monitoring_queue_rejects_invalid_worker_and_lease():
    import asyncio

    with pytest.raises(ValueError, match="worker_id"):
        asyncio.run(claim_next_monitoring_job(None, worker_id=""))
    with pytest.raises(ValueError, match="lease_seconds"):
        asyncio.run(claim_next_monitoring_job(None, worker_id="worker-1", lease_seconds=0))


def test_monitoring_queue_rejects_invalid_retry_configuration():
    import asyncio

    with pytest.raises(ValueError, match="retry bounds"):
        asyncio.run(
            fail_monitoring_job(
                None,
                job_id=None,
                worker_id="worker-1",
                attempts=1,
                max_attempts=3,
                error_code="transient",
                retry_base_seconds=10,
                retry_max_seconds=5,
            )
        )


def test_monitoring_error_codes_are_bounded_and_do_not_persist_exception_text():
    assert sanitize_monitoring_error_code("DB_TIMEOUT") == "db_timeout"
    assert sanitize_monitoring_error_code("password=secret-value") == "handler_error"
    assert sanitize_monitoring_error_code("x" * 500) == "handler_error"
