import shutil
from pathlib import Path

import pandas as pd
import pytest

from nfl_players import PlayerData
from nfl_players.scoring import SCORING_COLUMNS

FIXTURES = Path(__file__).parent / "fixtures"
REG_2025 = FIXTURES / "stats_player_reg_2025.parquet"
WEEK_2025 = FIXTURES / "stats_player_week_2025_sample.parquet"


def make_row(player_id, name, position="WR", group=None, season=2026, games=1, team="AAA", **stats):
    row = {c: 0 for c in SCORING_COLUMNS}
    row.update(
        player_id=player_id, player_name=name, player_display_name=name, position=position,
        position_group=group or position, season=season, season_type="REG", recent_team=team,
        games=games, targets=0, carries=0, attempts=0, completions=0, fantasy_points_ppr=0.0,
    )
    row.update(stats)
    return row


@pytest.fixture(scope="session")
def real_data():
    return PlayerData.from_frames(pd.read_parquet(REG_2025), pd.read_parquet(WEEK_2025), season=2025)


@pytest.fixture
def flat_data_dir(tmp_path):
    """A data dir with the 2025 fixture files in the flat layout."""
    shutil.copy(REG_2025, tmp_path / "stats_player_reg_2025.parquet")
    shutil.copy(WEEK_2025, tmp_path / "stats_player_week_2025.parquet")
    return tmp_path
