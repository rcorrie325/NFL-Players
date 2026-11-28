"""Regression tests for bugs in the original scraper-based code."""
import glob
import os

import pandas as pd
import pytest

from nfl_players import PlayerData, PlayerNotFoundError, PlayerStats
from nfl_players.data import normalize_frame, to_number
from nfl_players.stats import AmbiguousPlayerError
from conftest import make_row


def test_commas_in_yards_are_parsed():
    """Player_data.py:70/81 left '1,234' in Receiving Yards, which parsed as NaN -> 0 yard points."""
    reg = pd.DataFrame([make_row("00-1", "Big Receiver", games=17, receptions="100", receiving_yards="1,234")])
    pdata = PlayerData.from_frames(reg)
    ps = PlayerStats("Big Receiver", pdata)
    assert ps.count_receiving_yards(0.1) == pytest.approx(123.4)
    assert ps.total_points() == pytest.approx(223.4)


def test_decimal_points_are_kept():
    """Player_data.py:144 removed every '.', turning a 4.5 rushing average into 45."""
    s = pd.Series(["4.5", " 1,012.5 ", "", None])
    out = to_number(s)
    assert out.iloc[0] == 4.5
    assert out.iloc[1] == 1012.5
    assert out.iloc[2:].isna().all()
    df = normalize_frame(pd.DataFrame([make_row("00-1", "Back", rushing_yards="1,012", pacr="4.5")]), ["player_id", "season"])
    assert df.loc[0, "pacr"] == 4.5 and df.loc[0, "rushing_yards"] == 1012


def test_traded_player_is_not_double_counted():
    """Outer merges on names produced a cartesian product for players with a row per team."""
    reg = pd.DataFrame([
        make_row("00-7", "Traded Guy", team="AAA", games=8, receptions=30, receiving_yards=400, receiving_tds=2),
        make_row("00-7", "Traded Guy", team="BBB", games=9, receptions=40, receiving_yards=500, receiving_tds=3),
        make_row("00-8", "Stays Put", team="AAA", games=17, receptions=10, receiving_yards=100),
    ])
    pdata = PlayerData.from_frames(reg)
    assert len(pdata.final_data) == 2
    ps = PlayerStats("Traded Guy", pdata)
    assert ps.get_games_played() == 17
    assert ps.total_points() == pytest.approx(70 + 90 + 30)
    assert ps.row["recent_team"] == "BBB"


def test_traded_player_real_data(real_data):
    """In nflverse data a traded player has one season row; weekly rows span both teams and sum to it."""
    ps = PlayerStats("00-0034960", real_data)  # Jakobi Meyers, LV -> JAX in 2025
    weeks = real_data.weekly_for(ps.player_id)
    assert weeks["team"].nunique() == 2
    assert ps.weekly_points()["points"].sum() == pytest.approx(ps.total_points(), abs=0.01)
    assert ps.get_games_played() == len(weeks)


def test_missing_player_raises():
    """Player_Stats.py:16 returned None and the player silently scored 0."""
    pdata = PlayerData.from_frames(pd.DataFrame([make_row("00-1", "Someone")]))
    with pytest.raises(PlayerNotFoundError):
        PlayerStats("Nobody Atall", pdata)


def test_same_name_players_stay_separate():
    """Joining on names merged different people; joins are on player_id now."""
    reg = pd.DataFrame([
        make_row("00-1", "Josh Allen", position="QB", passing_yards=4000, games=17),
        make_row("00-2", "Josh Allen", position="LB", group="LB", games=17),
        make_row("00-3", "Alex Smith", position="WR", receiving_yards=100),
        make_row("00-4", "Alex Smith", position="TE", receiving_yards=50),
    ])
    pdata = PlayerData.from_frames(reg)
    assert len(pdata.final_data) == 4
    assert PlayerStats("Josh Allen", pdata).player_id == "00-1"  # the only fantasy-relevant one
    with pytest.raises(AmbiguousPlayerError):
        PlayerStats("Alex Smith", pdata)
    assert PlayerStats("00-4", pdata).position == "TE"


def test_seasons_are_never_mixed():
    """Only the passing URL was pinned to 2024, so seasons got mixed."""
    reg = pd.DataFrame([
        make_row("00-1", "Vet", season=2025, games=17, receiving_yards=1000),
        make_row("00-1", "Vet", season=2026, games=10, receiving_yards=200),
    ])
    pdata = PlayerData.from_frames(reg, season=2026)
    assert PlayerStats("Vet", pdata).total_points() == pytest.approx(20)
    assert PlayerStats("Vet", pdata, season=2025).total_points() == pytest.approx(100)


def test_games_from_one_source():
    """get_games_played picked Games/Games_y/Games_x depending on merge order."""
    pdata = PlayerData.from_frames(pd.DataFrame([make_row("00-1", "P", games=12, receptions=24)]))
    ps = PlayerStats("P", pdata)
    assert ps.get_games_played() == 12
    assert ps.calculate_Points() == pytest.approx(2.0)


def test_rows_without_player_id_are_dropped(real_data):
    """The nflverse season file has one team-level row with no player_id (games=272)."""
    assert real_data.season_data["player_id"].notna().all()
    assert real_data.season_data["games"].max() <= 18  # a traded player can play 18


def test_missing_column_is_an_error_not_zero():
    reg = pd.DataFrame([make_row("00-1", "P")]).drop(columns=["receiving_yards"])
    pdata = PlayerData.from_frames(reg)
    with pytest.raises(KeyError):
        PlayerStats("P", pdata).total_points()


def test_visualizer_does_not_mutate_shared_data(real_data, tmp_path, monkeypatch):
    """clean_numeric_columns turned Player/Position into NaN on the shared frame, breaking PlayerStats."""
    import matplotlib
    matplotlib.use("Agg")
    from nfl_players import PlayerVisualizer

    monkeypatch.chdir(tmp_path)
    before = real_data.final_data.copy()
    viz = PlayerVisualizer(real_data)
    assert viz.data["Player"].notna().all()
    pd.testing.assert_frame_equal(real_data.final_data, before)
    assert PlayerStats("Ja'Marr Chase", real_data).total_points() > 0
    assert viz.compare_players_stat("Receiving Yards", "Ja'Marr Chase", "Puka Nacua", show=False) is not None
    assert viz.top_players_by_stat("receiving_yards", 5, show=False) is not None
    assert viz.plot_stat_heatmap("passing_yards", "position", show=False) is not None
    assert glob.glob(os.path.join(tmp_path, "*.xlsx")) == []  # no spreadsheet litter


def test_shapiro_guard_for_tiny_samples():
    import matplotlib
    matplotlib.use("Agg")
    from nfl_players import PlayerVisualizer

    pdata = PlayerData.from_frames(pd.DataFrame([make_row("00-1", "A", receiving_yards=10), make_row("00-2", "B", receiving_yards=20)]))
    summary = PlayerVisualizer(pdata).describe_stat("receiving_yards")
    assert summary["n"] == 2 and "shapiro_p" not in summary


def test_old_import_paths_still_work():
    from Player_data import PlayerData as PD
    from Player_Stats import PlayerStats as PS
    from Data_Visualizer import PlayerVisualizer as PV  # noqa: F401
    assert PD is PlayerData and PS is PlayerStats
