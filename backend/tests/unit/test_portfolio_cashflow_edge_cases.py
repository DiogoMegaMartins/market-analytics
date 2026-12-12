from datetime import date
from decimal import Decimal

from app.services.portfolio.performance.mwr import calculate_money_weighted_return
from app.services.portfolio.performance.twr import calculate_time_weighted_return


def valuation(day: str, amount: str) -> dict[str, str]:
    return {
        "valuation_date": day,
        "total_value": amount,
        "recorded_at": f"{day}T12:00:00+00:00",
        "id": day,
    }


def test_twr_offsetting_same_day_flows_do_not_create_a_false_subperiod():
    result = calculate_time_weighted_return(
        [valuation("2026-01-01", "100"), valuation("2026-01-31", "110")],
        [
            {"flow_date": "2026-01-15", "flow_type": "DEPOSIT", "amount": "50"},
            {"flow_date": "2026-01-15", "flow_type": "WITHDRAWAL", "amount": "50"},
        ],
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
    )

    assert Decimal(result["time_weighted_return"]) == Decimal("0.1")
    assert result["external_cash_flow_count"] == 2
    assert Decimal(result["net_external_cash_flows"]) == Decimal("0")
    assert result["subperiod_count"] == 1


def test_mwr_offsetting_same_day_flows_are_net_zero_for_xirr():
    result = calculate_money_weighted_return(
        [valuation("2025-01-01", "100"), valuation("2026-01-01", "110")],
        [
            {"flow_date": "2025-06-01", "flow_type": "DEPOSIT", "amount": "25"},
            {"flow_date": "2025-06-01", "flow_type": "WITHDRAWAL", "amount": "25"},
        ],
        start_date=date(2025, 1, 1),
        end_date=date(2026, 1, 1),
    )

    assert Decimal(result["money_weighted_return"]).quantize(Decimal("0.0001")) == Decimal("0.1000")
    assert result["external_cash_flow_count"] == 2
    assert [row["date"] for row in result["cash_flows"]] == ["2025-01-01", "2026-01-01"]


def test_mwr_uses_actual_365_day_count_across_leap_year():
    result = calculate_money_weighted_return(
        [valuation("2024-01-01", "100"), valuation("2025-01-01", "110")],
        [],
        start_date=date(2024, 1, 1),
        end_date=date(2025, 1, 1),
    )

    expected = (Decimal("1.1") ** (Decimal(365) / Decimal(366))) - Decimal(1)
    actual = Decimal(result["money_weighted_return"])
    assert abs(actual - expected) < Decimal("0.0000001")
