"""PlayerStats: fantasy points for one player, and head-to-head / team comparisons.

Kept from the original: configurable scoring (default full PPR), per-game
average points (``calculate_Points``), ``compare_players``,
``compare_player_groups`` and ``calculate_points_with_starters``.

Fixed: one scoring defaults dict with partial overrides merged; a missing
player raises ``PlayerNotFoundError`` instead of silently scoring 0; games
played always comes from the nflverse ``games`` column; no unreachable
branches or swallowed exceptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from .data import PlayerData
from .scoring import POSITIONAL_ORDER, STAT_COLUMNS, fantasy_points, merge_scoring


class PlayerNotFoundError(LookupError):
    """No player with that name or id in the requested season."""


class AmbiguousPlayerError(LookupError):
    """More than one player matches a name; pass a player_id instead."""

    def __init__(self, name: str, candidates: pd.DataFrame):
        self.candidates = candidates[["player_id", "player_display_name", "position", "recent_team"]].to_dict("records")
        options = ", ".join(f"{c['player_id']} ({c['position']}, {c['recent_team']})" for c in self.candidates)
        super().__init__(f"{name!r} matches {len(self.candidates)} players: {options}. Use a player_id.")


# The bench rule from the original calculate_points_with_starters.
BENCH_FACTOR = 0.5
BENCH_MIN = 9.0


class PlayerStats:
    def __init__(self, player_name: str, player_data_instance: PlayerData, season: int | None = None):
        """``player_name`` may be a display name ("Josh Allen") or an nflverse player_id."""
        self.player_data_instance = player_data_instance
        self.season = int(season) if season is not None else player_data_instance.season
        matches = player_data_instance.find(player_name, self.season)
        if matches.empty:
            raise PlayerNotFoundError(f"No data found for player {player_name!r} in season {self.season}.")
        if len(matches) > 1:
            # Same name, different people (e.g. two "Justin Jefferson"s in 2026):
            # prefer a single fantasy-relevant match, otherwise make the caller choose.
            skill = matches[matches["position_group"].isin(["QB", "RB", "WR", "TE"])]
            if len(skill) != 1:
                raise AmbiguousPlayerError(player_name, matches)
            matches = skill
        self.row = matches.iloc[0]
        self.player_id: str = self.row["player_id"]
        self.player_name: str = self.row["player_display_name"]
        self.position: str = self.row["position"]
        self.position_group: str = self.row["position_group"]

    def __repr__(self) -> str:
        return f"PlayerStats({self.player_name!r}, id={self.player_id}, season={self.season})"

    def get_player_stats(self) -> pd.DataFrame:
        """The player's season row as a one-row DataFrame."""
        return self.row.to_frame().T

    # ---- individual stats -------------------------------------------------
    def count_stat(self, column_name: str, multiplier: float) -> float:
        """Points from one nflverse column (or a scoring key's combined columns)."""
        cols = STAT_COLUMNS.get(column_name, (column_name,))
        missing = [c for c in cols if c not in self.row.index]
        if missing:
            raise KeyError(f"Column(s) {missing} not found in player data.")
        values = pd.to_numeric(self.row[list(cols)], errors="coerce").fillna(0)
        return float(values.sum()) * float(multiplier)

    def count_receptions(self, receptions_score):
        return self.count_stat("receptions_score", receptions_score)

    def count_sacks(self, sack_score):
        return self.count_stat("sack_score", sack_score)

    def count_fumbles(self, fumble_score):
        return self.count_stat("fumble_score", fumble_score)

    def count_interceptions(self, interception_score):
        return self.count_stat("interception_score", interception_score)

    def count_rushing_yards(self, rushing_yards_score):
        return self.count_stat("rushing_yards_score", rushing_yards_score)

    def count_passing_yards(self, passing_yards_score):
        return self.count_stat("passing_yards_score", passing_yards_score)

    def count_receiving_yards(self, receiving_yards_score):
        return self.count_stat("receiving_yards_score", receiving_yards_score)

    def count_td_passing(self, td_score_passing):
        return self.count_stat("td_score_passing", td_score_passing)

    def count_receiving_td(self, receiving_score):
        return self.count_stat("td_receiving", receiving_score)

    def count_rushing_td(self, rushing_score):
        return self.count_stat("td_rushing", rushing_score)

    def count_2pt_conversions(self, pt_score):
        return self.count_stat("conversion_score", pt_score)

    def count_special_teams_td(self, st_score):
        return self.count_stat("td_special_teams", st_score)

    def get_games_played(self) -> int:
        """Regular-season games played (nflverse ``games``; one source for every player)."""
        return int(self.row.get("games", 0) or 0)

    # ---- totals -----------------------------------------------------------
    def total_points(self, scoring_params: Mapping[str, float] | None = None, preset: str | None = None) -> float:
        return float(fantasy_points(self.get_player_stats(), scoring_params, preset).iloc[0])

    def points_per_game(self, scoring_params: Mapping[str, float] | None = None, preset: str | None = None) -> float:
        games = self.get_games_played()
        return self.total_points(scoring_params, preset) / games if games > 0 else 0.0

    def calculate_Points(self, *args: float, **kwargs: float) -> float:
        """Average points per game.

        Accepts the original positional arguments (sack_score, receptions_score,
        fumble_score, interception_score, rushing_yards_score,
        passing_yards_score, receiving_yards_score, td_score_passing,
        td_receiving, td_rushing, conversion_score[, td_special_teams]) or
        keywords; anything not given uses the PPR default.
        """
        if len(args) > len(POSITIONAL_ORDER):
            raise TypeError(f"calculate_Points takes at most {len(POSITIONAL_ORDER)} scoring values")
        params = dict(zip(POSITIONAL_ORDER, args))
        params.update(kwargs)
        return self.points_per_game(params)

    def weekly_points(self, scoring_params: Mapping[str, float] | None = None, preset: str | None = None) -> pd.DataFrame:
        """Fantasy points for each week played: columns week, opponent_team, points."""
        weeks = self.player_data_instance.weekly_for(self.player_id, self.season)
        if weeks.empty:
            return pd.DataFrame(columns=["week", "opponent_team", "points"])
        return pd.DataFrame({
            "week": weeks["week"].astype(int).to_numpy(),
            "opponent_team": weeks.get("opponent_team", pd.Series(index=weeks.index, dtype=object)).to_numpy(),
            "points": fantasy_points(weeks, scoring_params, preset).to_numpy(),
        })

    # ---- comparisons ------------------------------------------------------
    @staticmethod
    def compare_players(*players: "PlayerStats", scoring_params: Mapping[str, float] | None = None) -> str:
        """Rank players by average points per game and describe each adjacent pair."""
        if len(players) < 2:
            return "At least two players are required for comparison."
        scoring = merge_scoring(scoring_params)
        ranked = sorted(((p.player_name, p.points_per_game(scoring)) for p in players), key=lambda x: x[1], reverse=True)
        lines = []
        for (name1, score1), (name2, score2) in zip(ranked, ranked[1:]):
            if np.isclose(score1, score2):
                lines.append(f"{name1} and {name2} have equal scores (Score: {score1:.2f})")
            else:
                lines.append(f"{name1} has a higher average than {name2} (Score: {score1:.2f} > {score2:.2f})")
        return "\n".join(lines)

    @staticmethod
    def group_points(
        group: Sequence["PlayerStats"],
        scoring_params: Mapping[str, float] | None = None,
        starters: Iterable[str] | None = None,
        bench_rule: bool = False,
        bench_factor: float = BENCH_FACTOR,
        bench_min: float = BENCH_MIN,
    ) -> dict:
        """Sum of each player's average points per game ("expected weekly points").

        Bench rule (optional, from the original code): a player not listed in
        ``starters`` has his per-game average multiplied by ``bench_factor``
        (0.5), and if the halved value is below ``bench_min`` (9) it counts as 0.
        So a bench player only adds value if he averages at least 18 points.
        ``starters`` may hold player_ids or display names.
        """
        scoring = merge_scoring(scoring_params)
        starter_keys = {str(s).casefold() for s in (starters or [])}
        rows, total = [], 0.0
        for player in group:
            ppg = player.points_per_game(scoring)
            is_starter = not bench_rule or player.player_id.casefold() in starter_keys or player.player_name.casefold() in starter_keys
            counted = ppg
            if not is_starter:
                counted = ppg * bench_factor
                if counted < bench_min:
                    counted = 0.0
            total += counted
            rows.append({
                "player_id": player.player_id, "name": player.player_name, "position": player.position,
                "points_per_game": round(ppg, 2), "starter": is_starter, "counted": round(counted, 2),
            })
        return {"total": round(total, 2), "players": rows}

    @staticmethod
    def _lead_message(points1: float, points2: float, label: str) -> str:
        diff = points1 - points2
        if np.isclose(diff, 0):
            return "Both groups have the same total points."
        if diff > 0:
            return f"{label} 1 leads {label} 2 by {diff:.2f} points."
        return f"{label} 2 leads {label} 1 by {-diff:.2f} points."

    @staticmethod
    def compare_player_groups(group1, group2, scoring_params=None) -> str:
        """Difference in summed per-game averages between two groups (no bench rule)."""
        p1 = PlayerStats.group_points(group1, scoring_params)["total"]
        p2 = PlayerStats.group_points(group2, scoring_params)["total"]
        return PlayerStats._lead_message(p1, p2, "Team")

    @staticmethod
    def calculate_points_with_starters(group1, starters1, group2, starters2, scoring_params=None) -> str:
        """Like compare_player_groups, but with the bench rule applied (see group_points)."""
        p1 = PlayerStats.group_points(group1, scoring_params, starters1, bench_rule=True)["total"]
        p2 = PlayerStats.group_points(group2, scoring_params, starters2, bench_rule=True)["total"]
        return PlayerStats._lead_message(p1, p2, "Group")


@dataclass
class Consistency:
    weeks: int
    mean: float
    std_dev: float
    floor: float  # 25th percentile
    ceiling: float  # 75th percentile
    best: float
    boom_weeks: int
    bust_weeks: int
    boom_threshold: float
    bust_threshold: float


# Weekly boom/bust thresholds in PPR-scale points, by position group.
BOOM_BUST = {"QB": (25.0, 12.0), "RB": (20.0, 8.0), "WR": (20.0, 8.0), "TE": (15.0, 6.0)}


def consistency(points: Sequence[float], position_group: str) -> Consistency:
    pts = np.asarray([p for p in points if p is not None and not np.isnan(p)], dtype=float)
    boom, bust = BOOM_BUST.get(position_group, (20.0, 8.0))
    if pts.size == 0:
        return Consistency(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0, boom, bust)
    return Consistency(
        weeks=int(pts.size),
        mean=round(float(pts.mean()), 2),
        std_dev=round(float(pts.std(ddof=1)) if pts.size > 1 else 0.0, 2),
        floor=round(float(np.percentile(pts, 25)), 2),
        ceiling=round(float(np.percentile(pts, 75)), 2),
        best=round(float(pts.max()), 2),
        boom_weeks=int((pts >= boom).sum()),
        bust_weeks=int((pts < bust).sum()),
        boom_threshold=boom,
        bust_threshold=bust,
    )
