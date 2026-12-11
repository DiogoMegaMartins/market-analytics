from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.metrics.evolution import (
    build_financial_evolution,
    select_compatible_metric_runs,
)


def _metric(metric_id, value, unit="USD", status="CALCULATED"):
    return {"metric_id": metric_id, "value": value, "unit": unit, "status": status}


def test_financial_evolution_flags_material_growth():
    result = build_financial_evolution(
        company_id="company-1", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.REVENUE", "1000")],
        current_metrics=[_metric("FIN.REVENUE", "1200")],
    )
    row = result["metrics"][0]
    assert row["absolute_change"] == "200"
    assert row["percentage_change"] == "20.0"
    assert row["materiality"] == "MATERIAL"
    assert result["summary"]["material_changes"] == 1
    assert result["interpretation"]["thesis_status_changed"] is False


def test_financial_evolution_marks_small_move_non_material():
    result = build_financial_evolution(
        company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.REVENUE", "100")],
        current_metrics=[_metric("FIN.REVENUE", "105")],
    )
    assert result["metrics"][0]["materiality"] == "NON_MATERIAL"


def test_financial_evolution_blocks_unit_mismatch():
    result = build_financial_evolution(
        company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.REVENUE", "100", "USD")],
        current_metrics=[_metric("FIN.REVENUE", "105", "EUR")],
    )
    assert result["metrics"][0]["materiality"] == "REVIEW_REQUIRED"
    assert result["metrics"][0]["absolute_change"] is None


def test_financial_evolution_does_not_compare_unavailable_metrics():
    result = build_financial_evolution(
        company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.FCF", "100", status="CALCULATED")],
        current_metrics=[_metric("FIN.FCF", None, status="UNAVAILABLE")],
    )
    assert result["metrics"][0]["materiality"] == "NOT_ASSESSED"


def test_financial_evolution_flags_nonpositive_base_for_review():
    result = build_financial_evolution(
        company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.FCF", "-10")],
        current_metrics=[_metric("FIN.FCF", "10")],
    )
    assert result["metrics"][0]["materiality"] == "REVIEW_REQUIRED"
    assert result["metrics"][0]["percentage_change"] is None


def test_financial_evolution_identifies_metrics_missing_from_one_period():
    result = build_financial_evolution(
        company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
        previous_metrics=[_metric("FIN.REVENUE", "100")],
        current_metrics=[],
    )
    assert result["metrics"][0]["materiality"] == "NOT_ASSESSED"


def test_financial_evolution_rejects_invalid_period_and_threshold():
    with pytest.raises(ValueError, match="earlier"):
        build_financial_evolution(
            company_id="c", from_fiscal_year=2024, to_fiscal_year=2024,
            previous_metrics=[], current_metrics=[],
        )
    with pytest.raises(ValueError, match="threshold"):
        build_financial_evolution(
            company_id="c", from_fiscal_year=2023, to_fiscal_year=2024,
            previous_metrics=[], current_metrics=[], threshold_pct=Decimal(0),
        )


def test_financial_evolution_route_is_company_scoped():
    from app.api.v1.endpoints.metrics import router

    route = next((item for item in router.routes if getattr(item, "path", None) ==
                  "/metrics/companies/{company_id}/evolution"), None)
    assert route is not None and "GET" in route.methods
    assert any(getattr(dependency.dependency, "__name__", "") == "require_company_access"
               for dependency in router.dependencies)



def _run(year, version, created, *, policy="LATEST_RESTATED", cutoff=None, run_id=None):
    return SimpleNamespace(
        id=run_id or f"{year}-{version}-{created}",
        fiscal_year=year,
        engine_version=version,
        resolution_policy=policy,
        as_known_at=cutoff,
        created_at=datetime.fromisoformat(created).replace(tzinfo=timezone.utc),
    )


def test_metric_evolution_selects_latest_shared_engine_version():
    runs = [
        _run(2023, "metrics-v1", "2025-01-01T00:00:00"),
        _run(2023, "metrics-v2", "2025-02-01T00:00:00"),
        _run(2024, "metrics-v1", "2025-03-01T00:00:00"),
        _run(2024, "metrics-v2", "2025-04-01T00:00:00"),
    ]
    previous, current = select_compatible_metric_runs(
        runs,
        from_fiscal_year=2023,
        to_fiscal_year=2024,
        resolution_policy="LATEST_RESTATED",
        as_known_at=None,
    )
    assert previous.engine_version == current.engine_version == "metrics-v2"


def test_metric_evolution_does_not_mix_resolution_policies_or_cutoffs():
    cutoff = date(2024, 12, 31)
    runs = [
        _run(2023, "metrics-v1", "2025-01-01T00:00:00",
             policy="AS_KNOWN_AT", cutoff=cutoff),
        _run(2024, "metrics-v1", "2025-02-01T00:00:00",
             policy="LATEST_RESTATED"),
    ]
    assert select_compatible_metric_runs(
        runs,
        from_fiscal_year=2023,
        to_fiscal_year=2024,
        resolution_policy="LATEST_RESTATED",
        as_known_at=None,
    ) is None


def test_metric_evolution_returns_no_pair_for_different_engine_versions():
    runs = [
        _run(2023, "metrics-v1", "2025-01-01T00:00:00"),
        _run(2024, "metrics-v2", "2025-02-01T00:00:00"),
    ]
    assert select_compatible_metric_runs(
        runs,
        from_fiscal_year=2023,
        to_fiscal_year=2024,
        resolution_policy="LATEST_RESTATED",
        as_known_at=None,
    ) is None
