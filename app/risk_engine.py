"""Flood-risk maths.

Every function here is pure so the model can be unit-tested without a
database, network or running server.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from app.config import RiskThresholds, RiskWeights


LEVELS: dict[str, dict[str, str]] = {
    "low": {
        "label": "Low",
        "color": "#18855f",
        "icon": "✓",
        "advice": "Normal travel possible. Stay aware of ponding on service roads.",
    },
    "moderate": {
        "label": "Moderate",
        "color": "#c98a00",
        "icon": "!",
        "advice": "Allow extra time and avoid underpasses and lake-side stretches.",
    },
    "high": {
        "label": "High",
        "color": "#d05a12",
        "icon": "▲",
        "advice": "Waterlogging likely. Prefer higher ground and elevated corridors.",
    },
    "severe": {
        "label": "Severe",
        "color": "#b3261e",
        "icon": "✕",
        "advice": "Do not enter flooded roads. Divert or postpone the trip.",
    },
}


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def classify_risk(score: float, thresholds: RiskThresholds | None = None) -> str:
    """Map a 0-100 score to a band.

    Below 30 is Low, 30-60 Moderate, 60-80 High, above 80 Severe (red alert).
    """

    bands = thresholds or RiskThresholds()
    if score > bands.severe:
        return "severe"
    if score > bands.high:
        return "high"
    if score >= bands.moderate:
        return "moderate"
    return "low"


def level_meta(level: str) -> dict[str, str]:
    return LEVELS.get(level, LEVELS["low"])


@dataclass(frozen=True)
class HotspotFactors:
    elevation_factor: float
    drainage_factor: float
    history_factor: float


def compute_hotspot_risk(
    *,
    rainfall_mm_hr: float,
    cumulative_24h_mm: float,
    elevation_factor: float,
    drainage_factor: float,
    history_factor: float,
    weights: RiskWeights | None = None,
    rain_capacity_mm_hr: float = 40.0,
    cumulative_capacity_mm: float = 150.0,
    thresholds: RiskThresholds | None = None,
    crowd_bonus: float = 0.0,
) -> dict:
    """Weighted flood-risk index for one hotspot on a 0-100 scale."""

    active_weights = (weights or RiskWeights()).normalised()
    components = {
        "rain": clamp(max(0.0, rainfall_mm_hr) / max(rain_capacity_mm_hr, 0.1)),
        "cumulative": clamp(max(0.0, cumulative_24h_mm) / max(cumulative_capacity_mm, 0.1)),
        "history": clamp(history_factor),
        "elevation": clamp(elevation_factor),
        "drainage": clamp(drainage_factor),
    }

    weighted = (
        active_weights.rain * components["rain"]
        + active_weights.cumulative * components["cumulative"]
        + active_weights.history * components["history"]
        + active_weights.elevation * components["elevation"]
        + active_weights.drainage * components["drainage"]
    )

    score = clamp(weighted * 100.0 + max(0.0, min(crowd_bonus, 15.0)), 0.0, 100.0)
    score = round(score, 1)
    level = classify_risk(score, thresholds)
    meta = level_meta(level)

    return {
        "score": score,
        "level": level,
        "label": meta["label"],
        "color": meta["color"],
        "icon": meta["icon"],
        "advice": meta["advice"],
        "components": {key: round(value, 3) for key, value in components.items()},
    }


def score_route_risk(
    encounters: Iterable[Mapping[str, float]],
    *,
    buffer_m: float = 150.0,
) -> dict:
    """Aggregate hotspot encounters into one route score.

    ``encounters`` holds ``risk`` (0-100) and ``distance_m`` for each hotspot
    inside the route buffer.  The strongest encounter dominates, tempered by
    the weighted mean so a route with several wet spots ranks worse.
    """

    items = [
        (float(item["risk"]), max(0.0, float(item["distance_m"])))
        for item in encounters
        if item.get("risk") is not None
    ]
    if not items:
        return {"score": 0.0, "level": "low", "label": "Low", "color": LEVELS["low"]["color"],
                "icon": LEVELS["low"]["icon"], "hotspot_count": 0}

    strongest = max(risk for risk, _ in items)
    weights = [max(0.15, 1.0 - min(distance, buffer_m) / max(buffer_m, 1.0)) for _, distance in items]
    weighted_mean = sum(risk * weight for (risk, _), weight in zip(items, weights)) / sum(weights)

    score = round(clamp(0.6 * strongest + 0.4 * weighted_mean, 0.0, 100.0), 1)
    level = classify_risk(score)
    meta = level_meta(level)
    return {
        "score": score,
        "level": level,
        "label": meta["label"],
        "color": meta["color"],
        "icon": meta["icon"],
        "hotspot_count": len(items),
    }


def time_penalty_minutes(eta_min: float, fastest_eta_min: float) -> float:
    """Extra waiting/congestion cost used only for ranking (max 25 points)."""

    return round(clamp((eta_min - fastest_eta_min) * 2.5, 0.0, 25.0), 1)


def route_rank_score(risk_score: float, eta_min: float, fastest_eta_min: float) -> float:
    """Safest route minimises flood risk plus a bounded time penalty."""

    return round(risk_score + time_penalty_minutes(eta_min, fastest_eta_min), 1)
