import pandas as pd
import pytest

from nfl_players import DEFAULT_SCORING, PRESETS, PlayerData, PlayerStats, fantasy_points, merge_scoring
from conftest import make_row


def frame(**stats):
    return pd.DataFrame([make_row("00-1", "Test Player", games=2, **stats)])


def test_default_is_full_ppr():
    assert DEFAULT_SCORING["receptions_score"] == 1
    assert PRESETS["half"]["receptions_score"] == 0.5
    assert PRESETS["standard"]["receptions_score"] == 0


def test_points_math():
    df = frame(passing_yards=300, passing_tds=2, passing_interceptions=1, rushing_yards=50, rushing_tds=1,
               receptions=5, receiving_yards=40, receiving_tds=1, rushing_fumbles_lost=1, sack_fumbles_lost=1,
               rushing_2pt_conversions=1, special_teams_tds=1, sacks_suffered=3)
    # 12 + 8 - 2 + 5 + 6 + 5 + 4 + 6 - 4 + 2 + 6 = 48
    assert fantasy_points(df).iloc[0] == pytest.approx(48.0)
    assert fantasy_points(df, preset="half").iloc[0] == pytest.approx(45.5)
    assert fantasy_points(df, preset="standard").iloc[0] == pytest.approx(43.0)
    assert fantasy_points(df, {"sack_score": -1}).iloc[0] == pytest.approx(45.0)


def test_partial_override_merges_defaults():
    merged = merge_scoring({"td_score_passing": 6})
    assert merged["td_score_passing"] == 6
    assert merged["receptions_score"] == 1  # untouched defaults survive
    assert merge_scoring({"receptions_score": 0.25}, preset="standard")["receptions_score"] == 0.25


@pytest.mark.parametrize("bad", [{"receptions": 1}, {"td_rushing": float("nan")}])
def test_bad_scoring_raises(bad):
    with pytest.raises(ValueError):
        merge_scoring(bad)


def test_unknown_preset():
    with pytest.raises(ValueError):
        merge_scoring(preset="superflex")


def test_calculate_points_positional_and_partial():
    pdata = PlayerData.from_frames(frame(receptions=10, receiving_yards=100, receiving_tds=1))
    ps = PlayerStats("Test Player", pdata)
    # (10 + 10 + 6) / 2 games
    assert ps.calculate_Points() == pytest.approx(13.0)
    # Owner's positional order: sack, receptions, fumble, int, rush yd, pass yd, rec yd, pass td, rec td, rush td, 2pt
    assert ps.calculate_Points(0, 0.5, -2, -2, 0.1, 0.04, 0.1, 4, 6, 6, 2) == pytest.approx(10.5)
    assert ps.calculate_Points(receptions_score=0) == pytest.approx(8.0)
    assert ps.total_points() == pytest.approx(26.0)


def test_compare_players_text():
    reg = pd.DataFrame([
        make_row("00-1", "Alpha", games=1, receptions=10),
        make_row("00-2", "Bravo", games=1, receptions=5),
        make_row("00-3", "Charlie", games=1, receptions=5),
    ])
    pdata = PlayerData.from_frames(reg)
    a, b, c = (PlayerStats(n, pdata) for n in ("Alpha", "Bravo", "Charlie"))
    text = PlayerStats.compare_players(c, a, b)
    assert text.splitlines()[0] == "Alpha has a higher average than Charlie (Score: 10.00 > 5.00)"
    assert "equal scores" in text.splitlines()[1]
    assert PlayerStats.compare_players(a) == "At least two players are required for comparison."


def test_group_and_bench_rule():
    reg = pd.DataFrame([
        make_row("00-1", "Star", games=1, receiving_yards=300),   # 30 ppg
        make_row("00-2", "Depth", games=1, receiving_yards=100),  # 10 ppg
        make_row("00-3", "Other", games=1, receiving_yards=250),  # 25 ppg
    ])
    pdata = PlayerData.from_frames(reg)
    star, depth, other = (PlayerStats(n, pdata) for n in ("Star", "Depth", "Other"))
    assert PlayerStats.compare_player_groups([star, depth], [other]) == "Team 1 leads Team 2 by 15.00 points."
    res = PlayerStats.group_points([star, depth], starters=["00-1"], bench_rule=True)
    assert res["total"] == 30  # bench 10 -> 5 < 9 -> 0
    res = PlayerStats.group_points([star, depth], starters=[], bench_rule=True)
    assert res["total"] == 15  # 30 -> 15 counts, 10 -> 5 -> 0
    msg = PlayerStats.calculate_points_with_starters([star, depth], ["Star"], [other], ["Other"])
    assert msg == "Group 1 leads Group 2 by 5.00 points."
    # bench rule off: everything counts in full
    assert PlayerStats.group_points([star, depth], starters=[], bench_rule=False)["total"] == 40
