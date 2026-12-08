"""Unit tests for route aggregation and ranking."""

from app.risk_engine import (
    classify_risk,
    route_rank_score,
    score_route_risk,
    time_penalty_minutes,
)


def test_more_hotspots_on_route_raise_the_score():
    one = score_route_risk([{"risk": 55, "distance_m": 20}], buffer_m=150)
    two = score_route_risk(
        [{"risk": 55, "distance_m": 20}, {"risk": 55, "distance_m": 20}],
        buffer_m=150,
    )
    assert two["score"] >= one["score"]
    assert two["hotspot_count"] == 2


def test_closer_hotspot_weighs_more():
    near = score_route_risk([{"risk": 80, "distance_m": 5}], buffer_m=150)
    far = score_route_risk([{"risk": 80, "distance_m": 140}], buffer_m=150)
    assert near["score"] >= far["score"]


def test_time_penalty_is_bounded_and_zero_for_fastest():
    assert time_penalty_minutes(30, 30) == 0
    assert time_penalty_minutes(40, 30) == 25.0
    assert time_penalty_minutes(31, 30) == 2.5


def test_safest_route_wins_even_if_slightly_slower():
    safest = route_rank_score(risk_score=12, eta_min=34, fastest_eta_min=28)
    risky = route_rank_score(risk_score=88, eta_min=28, fastest_eta_min=28)
    assert safest < risky
    assert risky == 88


def test_time_penalty_can_outweigh_a_small_risk_difference():
    short_risky = route_rank_score(risk_score=30, eta_min=30, fastest_eta_min=30)
    long_safe = route_rank_score(risk_score=20, eta_min=33, fastest_eta_min=30)
    assert long_safe < short_risky  # 27.5 vs 30: 4 min slower is worth it
    much_slower = route_rank_score(risk_score=20, eta_min=40, fastest_eta_min=30)
    assert much_slower > short_risky  # 45 > 30: too slow to be worth it


def test_route_score_labels_are_consistent_with_bands():
    for risk in (0, 20, 45, 70, 95):
        result = score_route_risk([{"risk": risk, "distance_m": 10}])
        assert result["level"] == classify_risk(result["score"])
