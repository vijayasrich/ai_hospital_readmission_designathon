"""Bed-capacity impact estimate for the intervention programme.

expected readmissions (no programme)    = sum(p_i)
expected readmissions (with programme)  = sum(p_i * (1 - RRR_i * adherence))
avoided readmissions                    = difference
bed-days freed                          = avoided * average readmission length of stay
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CapacityAssumptions:
    avg_readmission_los_days: float = 5.0      # dataset mean index LOS is ~4.4 days; readmissions tend to be longer
    cost_per_bed_day_usd: float = 2000.0
    adherence: float = 0.7                     # share of planned interventions that are actually delivered & effective
    total_beds: int = 400
    occupancy: float = 0.85
    period_days: int = 30


def estimate(plans: list[dict], a: CapacityAssumptions) -> dict:
    """``plans``: list of {"risk_prob": float, "rrr": float, "programme_cost": float}."""
    base = sum(p["risk_prob"] for p in plans)
    with_prog = sum(p["risk_prob"] * (1 - p["rrr"] * a.adherence) for p in plans)
    avoided = base - with_prog
    bed_days = avoided * a.avg_readmission_los_days
    capacity_bed_days = a.total_beds * a.period_days
    occupied = capacity_bed_days * a.occupancy
    prog_cost = sum(p["programme_cost"] for p in plans)
    gross_saving = bed_days * a.cost_per_bed_day_usd
    return {
        "patients": len(plans),
        "expected_readmissions_baseline": base,
        "expected_readmissions_with_programme": with_prog,
        "avoided_readmissions": avoided,
        "relative_reduction": (avoided / base) if base else 0.0,
        "bed_days_freed": bed_days,
        "beds_equivalent_freed": bed_days / a.period_days,
        "pct_of_occupied_bed_days": (bed_days / occupied) if occupied else 0.0,
        "programme_cost_usd": prog_cost,
        "gross_saving_usd": gross_saving,
        "net_saving_usd": gross_saving - prog_cost,
        "roi": (gross_saving / prog_cost) if prog_cost else 0.0,
    }
