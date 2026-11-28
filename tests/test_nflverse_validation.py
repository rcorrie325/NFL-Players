"""Our default (PPR) scoring vs nflverse's own fantasy_points_ppr, on real data."""
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nfl_players import PlayerData, fantasy_points, merge_scoring
from nfl_players import store
from conftest import REG_2025


def _compare(reg: pd.DataFrame):
    pdata = PlayerData.from_frames(reg)
    df = pdata.season_frame()
    ours = fantasy_points(df)
    theirs = df["fantasy_points_ppr"].fillna(0)
    return df, ours, theirs


def test_default_ppr_matches_nflverse_2025():
    df, ours, theirs = _compare(pd.read_parquet(REG_2025))
    assert len(df) > 1500
    np.testing.assert_allclose(ours, theirs, atol=0.01)
    np.testing.assert_allclose(fantasy_points(df, preset="standard"), df["fantasy_points"].fillna(0), atol=0.01)


def test_documented_difference_without_special_teams_tds():
    """The owner's original 11 scoring keys had no special-teams TD term. Without it the only
    gap to nflverse is exactly 6 points per special-teams (return) TD."""
    df, ours, theirs = _compare(pd.read_parquet(REG_2025))
    legacy = fantasy_points(df, {"td_special_teams": 0})
    gap = theirs - legacy
    np.testing.assert_allclose(gap, 6 * df["special_teams_tds"].fillna(0), atol=0.01)
    assert (gap.abs() > 0.01).sum() == (df["special_teams_tds"].fillna(0) > 0).sum() > 0


def test_weekly_points_match_nflverse(real_data):
    w = real_data.weekly
    np.testing.assert_allclose(fantasy_points(w), w["fantasy_points_ppr"].fillna(0), atol=0.01)


@pytest.mark.skipif(not os.environ.get("NFL_DATA_DIR"), reason="set NFL_DATA_DIR to check every stored season")
def test_stored_seasons_match_nflverse():
    root = Path(os.environ["NFL_DATA_DIR"])
    seasons = store.available_seasons(root)
    assert seasons
    for s in seasons:
        pdata = PlayerData(season=s, seasons=[s], data_dir=root)
        for frame in (pdata.season_frame(s), pdata.weekly):
            np.testing.assert_allclose(fantasy_points(frame), frame["fantasy_points_ppr"].fillna(0), atol=0.01, err_msg=str(s))
