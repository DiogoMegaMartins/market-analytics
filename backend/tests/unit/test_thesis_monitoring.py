from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.services.thesis.evaluation import material_change


def test_material_change_is_deterministic_and_includes_exact_boundary():
    assert material_change("100", "120", threshold_percent=Decimal(20)) == {
        "previous_value": "100", "current_value": "120", "change_percent": "20",
        "threshold_percent": "20",
    }


def test_material_change_uses_absolute_baseline_and_handles_zero():
    assert material_change("-100", "-125", threshold_percent=Decimal(20))["change_percent"] == "25"
    assert material_change("0", "1", threshold_percent=Decimal(20))["change_percent"] == "UNBOUNDED_FROM_ZERO"
    assert material_change("100", "119", threshold_percent=Decimal(20)) is None


def test_invalid_and_non_finite_values_do_not_alert():
    assert material_change("not-a-number", "2", threshold_percent=Decimal(20)) is None
    assert material_change("NaN", "2", threshold_percent=Decimal(20)) is None


def test_monitoring_routes_and_models_are_registered():
    from app.api.v1.endpoints.thesis import AlertStatusInput, router
    from app.models import Base

    paths = {route.path for route in router.routes}
    assert "/thesis/{thesis_id}/monitor" in paths
    assert "/thesis/{thesis_id}/alerts" in paths
    assert "/thesis/{thesis_id}/alerts/{alert_id}" in paths
    assert "investment_thesis_alerts" in Base.metadata.tables
    assert "investment_thesis_alert_events" in Base.metadata.tables
    with pytest.raises(ValidationError):
        AlertStatusInput(status="PENDING")


def test_alert_response_exposes_metric_run_provenance_and_review_history_contract():
    from app.api.v1.endpoints.thesis import router

    route = next(route for route in router.routes if route.path == "/thesis/{thesis_id}/alerts")
    assert route.methods == {"GET"}
    # The response contract includes the persisted run metadata and each immutable
    # status transition; this test guards route registration while PostgreSQL
    # integration exercises the joined records.
    assert "FinancialMetricRun" in route.endpoint.__code__.co_names
    assert "metric_run" in route.endpoint.__code__.co_varnames
    assert "history" in route.endpoint.__code__.co_varnames


def test_monitoring_job_model_is_tenant_scoped_and_durable():
    from app.models import Base
    from app.models.thesis_monitoring_job import ThesisMonitoringJob

    table = Base.metadata.tables["thesis_monitoring_jobs"]
    assert ThesisMonitoringJob.__tablename__ == "thesis_monitoring_jobs"
    assert {"company_id", "thesis_id", "version_id", "idempotency_key",
            "status", "attempts", "max_attempts", "available_at",
            "locked_by", "lease_expires_at"}.issubset(table.columns.keys())
    assert any("idempotency_key" in constraint.columns
               for constraint in table.constraints if hasattr(constraint, "columns"))
    assert any(index.name == "ix_thesis_monitoring_jobs_queue" for index in table.indexes)
    assert any(index.name == "ix_thesis_monitoring_jobs_expired_lease"
               for index in table.indexes)



def test_thesis_notification_model_and_inbox_routes_are_registered():
    from app.api.v1.endpoints.thesis_notifications import router
    from app.models import Base
    from app.models.thesis_notifications import ThesisAlertNotification

    table = Base.metadata.tables["thesis_alert_notifications"]
    assert ThesisAlertNotification.__tablename__ == "thesis_alert_notifications"
    assert {"company_id", "thesis_id", "alert_id", "recipient_user_id",
            "status", "delivered_at", "read_at"}.issubset(table.columns.keys())
    assert any(index.name == "ix_thesis_alert_notifications_inbox" for index in table.indexes)
    paths = {route.path for route in router.routes}
    assert "/thesis/companies/{company_id}/notifications" in paths
    assert "/thesis/companies/{company_id}/notifications/{notification_id}/read" in paths
    read_route = next(route for route in router.routes if route.path.endswith("/{notification_id}/read"))
    assert read_route.methods == {"PATCH"}



def test_notification_outbox_model_is_durable_and_registered():
    from app.models import Base
    from app.models.thesis_notification_outbox import ThesisNotificationOutbox

    table = Base.metadata.tables["thesis_notification_outbox"]
    assert ThesisNotificationOutbox.__tablename__ == "thesis_notification_outbox"
    assert {"company_id", "thesis_id", "alert_id", "recipient_user_id", "status",
            "attempts", "max_attempts", "available_at", "locked_by",
            "lease_expires_at", "last_error", "sent_at"}.issubset(table.columns.keys())
    assert any(index.name == "ix_thesis_notification_outbox_queue" for index in table.indexes)
    assert any(index.name == "ix_thesis_notification_outbox_expired_lease" for index in table.indexes)


def test_uncalculated_metric_never_becomes_a_threshold_breach():
    from app.services.thesis.evaluation import evaluate_thesis_assumptions

    result = evaluate_thesis_assumptions(
        assumptions=[{
            "assumption_id": "growth",
            "description": "Revenue grows",
            "metric_id": "revenue_growth",
            "condition": "ABOVE",
            "threshold": "100",
            "unit": "USD",
        }],
        metrics=[{
            "metric_id": "revenue_growth",
            "value": None,
            "unit": "USD",
            "status": "NOT_CALCULATED",
        }],
        fiscal_year=2025,
    )

    assert result["overall_status"] == "INSUFFICIENT_DATA"
    assert result["assumption_evaluations"][0]["status"] == "UNKNOWN"
    assert result["assumption_evaluations"][0]["observed_value"] is None
