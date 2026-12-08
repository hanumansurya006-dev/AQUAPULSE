"""Unit tests for the pure flood-risk model."""

from app.config import RiskThresholds, RiskWeights
from app.risk_engine import (
    classify_risk,
    compute_hotspot_risk,
    level_meta,
    score_route_risk,
)

BASELINE = dict(
    elevation_factor=0.9,
    drainage_factor=0.88,
    history_factor=0.95,
)


def test_band_boundaries_match_spec():
    assert classify_risk(0) == "low"
    assert classify_risk(29.9) == "low"
    assert classify_risk(30) == "moderate"
    assert classify_risk(60) == "moderate"
    assert classify_risk(60.1) == "high"
    assert classify_risk(80) == "high"
    assert classify_risk(80.1) == "severe"


def test_no_rain_on_a_hotspot_stays_low():
    risk = compute_hotspot_risk(rainfall_mm_hr=0, cumulative_24h_mm=0, **BASELINE)
    assert risk["score"] < 30
    assert risk["level"] == "low"


def test_cloudburst_crosses_the_red_threshold():
    risk = compute_hotspot_risk(rainfall_mm_hr=60, cumulative_24h_mm=150, **BASELINE)
    assert risk["score"] > 80
    assert risk["level"] == "severe"


def test_score_increases_with_rainfall():
    scores = [
        compute_hotspot_risk(rainfall_mm_hr=mm, cumulative_24h_mm=mm * 4, **BASELINE)["score"]
        for mm in (0, 5, 10, 20, 40)
    ]
    assert scores == sorted(scores)
    assert len(set(scores)) == len(scores)


def test_drainage_and_elevation_reduce_risk_on_high_ground():
    low_ground = compute_hotspot_risk(
        rainfall_mm_hr=20, cumulative_24h_mm=80, elevation_factor=1.0, drainage_factor=1.0, history_factor=1.0
    )["score"]
    high_ground = compute_hotspot_risk(
        rainfall_mm_hr=20, cumulative_24h_mm=80, elevation_factor=0.1, drainage_factor=0.1, history_factor=0.1
    )["score"]
    assert high_ground < low_ground


def test_weights_are_normalised():
    custom = RiskWeights(rain=2, cumulative=2, history=1, elevation=1, drainage=1)
    normalised = custom.normalised()
    assert abs(sum(normalised.as_dict().values()) - 1.0) < 1e-9
    assert normalised.rain > normalised.history


def test_crowd_bonus_is_capped():
    base = compute_hotspot_risk(rainfall_mm_hr=5, cumulative_24h_mm=20, **BASELINE)["score"]
    boosted = compute_hotspot_risk(rainfall_mm_hr=5, cumulative_24h_mm=20, crowd_bonus=500, **BASELINE)["score"]
    assert boosted == min(100.0, round(base + 15.0, 1))


def test_route_score_without_hotspots_is_low():
    assert score_route_risk([])["score"] == 0.0


def test_route_score_is_dominated_by_the_worst_hotspot():
    mild = score_route_risk([{"risk": 25, "distance_m": 10}], buffer_m=150)
    severe = score_route_risk([{"risk": 95, "distance_m": 10}], buffer_m=150)
    assert severe["score"] > mild["score"]
    assert severe["level"] == "severe"


def test_level_meta_provides_label_colour_and_icon():
    for level in ("low", "moderate", "high", "severe"):
        meta = level_meta(level)
        assert meta["label"]
        assert meta["color"].startswith("#")
        assert meta["icon"]


def test_threshold_override_moves_the_red_band():
    risk = compute_hotspot_risk(
        rainfall_mm_hr=60,
        cumulative_24h_mm=150,
        thresholds=RiskThresholds(moderate=10, high=40, severe=99),
        **BASELINE,
    )
    assert risk["level"] != "severe"
