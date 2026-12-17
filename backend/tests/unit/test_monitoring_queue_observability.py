from app.services.monitoring.queue_observability import _render_queue_snapshot


def test_queue_metrics_render_fixed_states_without_sensitive_identifiers() -> None:
    rendered = _render_queue_snapshot(
        {"PENDING": 3, "PROCESSING": 2, "RETRY": 1, "COMPLETED": 8, "DEAD": 1},
        oldest_ready_age_seconds=42.25,
        expired_leases=2,
        database_up=True,
    )
    assert 'market_analytics_monitoring_queue_jobs{state="pending"} 3' in rendered
    assert 'market_analytics_monitoring_queue_jobs{state="dead"} 1' in rendered
    assert "market_analytics_monitoring_queue_oldest_ready_age_seconds 42.250" in rendered
    assert "market_analytics_monitoring_queue_expired_leases 2" in rendered
    assert 'market_analytics_notification_outbox_jobs{state="pending"} 0' in rendered
    assert "market_analytics_notification_outbox_expired_leases 0" in rendered
    assert "company_id" not in rendered
    assert "thesis_id" not in rendered
    assert "user_id" not in rendered


def test_queue_metrics_report_database_unavailable_without_leaking_details() -> None:
    rendered = _render_queue_snapshot(
        {},
        oldest_ready_age_seconds=0,
        expired_leases=0,
        database_up=False,
    )
    assert "market_analytics_monitoring_queue_database_up 0" in rendered
    assert 'market_analytics_monitoring_queue_jobs{state="pending"} 0' in rendered
    assert 'market_analytics_notification_outbox_jobs{state="pending"} 0' in rendered
