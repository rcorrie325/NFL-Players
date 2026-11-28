"""Leaderboards, within-position percentiles and "similar players"."""

from __future__ import annotations

from typing import Mapping

import numpy as np
import pandas as pd

from .data import FANTASY_GROUPS, PlayerData
from .scoring import fantasy_points

# Per-game features used for similarity, by position group.
SIMILARITY_FEATURES: dict[str, tuple[str, ...]] = {
    "QB": ("attempts", "completions", "passing_yards", "passing_tds", "passing_interceptions",
           "carries", "rushing_yards", "rushing_tds", "fantasy_points_ppr"),
    "RB": ("carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards",
           "receiving_tds", "fantasy_points_ppr"),
    "WR": ("targets", "receptions", "receiving_yards", "receiving_tds", "receiving_air_yards",
           "receiving_yards_after_catch", "carries", "fantasy_points_ppr"),
    "TE": ("targets", "receptions", "receiving_yards", "receiving_tds", "receiving_air_yards",
           "receiving_yards_after_catch", "fantasy_points_ppr"),
}

# Radar axes: label -> function of a season frame returning per-game values.
RADAR_AXES = ("Points/G", "Yards/G", "TDs/G", "Opportunities/G", "Yards/Opp")

DEFAULT_MIN_GAMES = 4


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce").fillna(0) if col in df.columns else pd.Series(0.0, index=df.index)


def scored_frame(pdata: PlayerData, season: int, scoring: Mapping[str, float] | None = None) -> pd.DataFrame:
    """Fantasy players of a season with ``points`` and ``ppg`` under the given scoring."""
    df = pdata.fantasy_frame(season).copy()
    df["points"] = fantasy_points(df, scoring)
    games = df["games"].replace(0, np.nan)
    df["ppg"] = (df["points"] / games).fillna(0.0)
    return df


def leaderboard(pdata: PlayerData, season: int, scoring=None, position: str | None = None,
                sort: str = "points", min_games: int = 1, limit: int = 50) -> pd.DataFrame:
    df = scored_frame(pdata, season, scoring)
    if position:
        df = df[(df["position_group"] == position) | (df["position"] == position)]
    df = df[df["games"] >= min_games]
    df = df.sort_values([sort, "points"], ascending=False).head(limit).reset_index(drop=True)
    df["rank"] = np.arange(1, len(df) + 1)
    return df


def radar_values(df: pd.DataFrame) -> pd.DataFrame:
    """Per-game radar metrics (expects ``ppg`` from scored_frame)."""
    games = df["games"].replace(0, np.nan)
    yards = _num(df, "passing_yards") + _num(df, "rushing_yards") + _num(df, "receiving_yards")
    tds = _num(df, "passing_tds") + _num(df, "rushing_tds") + _num(df, "receiving_tds") + _num(df, "special_teams_tds")
    opps = _num(df, "attempts") + _num(df, "carries") + _num(df, "targets")
    out = pd.DataFrame({
        "Points/G": df["ppg"],
        "Yards/G": yards / games,
        "TDs/G": tds / games,
        "Opportunities/G": opps / games,
        "Yards/Opp": yards / opps.replace(0, np.nan),
    }, index=df.index)
    return out.fillna(0.0)


def percentiles(pdata: PlayerData, season: int, player_ids: list[str], scoring=None,
                min_games: int = DEFAULT_MIN_GAMES) -> dict[str, dict]:
    """Within-position-group percentiles (0-100) of the radar metrics.

    The comparison pool is every player in the same position group with at
    least ``min_games`` games. Percentile = share of the pool at or below the
    player's value, so it is defined even for players outside the pool.
    """
    df = scored_frame(pdata, season, scoring)
    values = radar_values(df)
    out = {}
    for pid in player_ids:
        row = df[df["player_id"] == pid]
        if row.empty:
            continue
        group = row.iloc[0]["position_group"]
        pool_mask = (df["position_group"] == group) & (df["games"] >= min_games)
        pool = values[pool_mask]
        mine = values.loc[row.index[0]]
        pct = {axis: (round(float((pool[axis] <= mine[axis]).mean() * 100), 1) if len(pool) else None) for axis in RADAR_AXES}
        out[pid] = {
            "position_group": group,
            "pool_size": int(len(pool)),
            "percentiles": pct,
            "values": {axis: round(float(mine[axis]), 2) for axis in RADAR_AXES},
        }
    return out


def similar_players(pdata: PlayerData, player_id: str, season: int, k: int = 5, metric: str = "cosine",
                    min_games: int = DEFAULT_MIN_GAMES) -> list[dict]:
    """Nearest players in the same position group by z-scored per-game stats.

    Features are per-game values of ``SIMILARITY_FEATURES[group]``, z-scored
    within the pool (same group, same season, >= ``min_games`` games).
    ``metric`` is "cosine" (shape of production) or "euclidean" (magnitude too).
    """
    if metric not in ("cosine", "euclidean"):
        raise ValueError("metric must be 'cosine' or 'euclidean'")
    df = pdata.fantasy_frame(season)
    target = df[df["player_id"] == player_id]
    if target.empty:
        raise LookupError(f"Player {player_id} not found in season {season}")
    group = target.iloc[0]["position_group"]
    if group not in SIMILARITY_FEATURES:
        return []
    pool = df[(df["position_group"] == group) & ((df["games"] >= min_games) | (df["player_id"] == player_id))]
    feats = list(SIMILARITY_FEATURES[group])
    per_game = pool[feats].apply(pd.to_numeric, errors="coerce").fillna(0).div(pool["games"].replace(0, np.nan), axis=0).fillna(0)
    std = per_game.std(ddof=0).replace(0, np.nan)
    z = ((per_game - per_game.mean()) / std).fillna(0.0)
    idx = pool.index[pool["player_id"] == player_id][0]
    me = z.loc[idx].to_numpy()
    others = z.drop(index=idx)
    mat = others.to_numpy()
    if metric == "cosine":
        denom = np.linalg.norm(mat, axis=1) * (np.linalg.norm(me) or np.nan)
        sim = (mat @ me) / np.where(denom == 0, np.nan, denom)
        order = np.argsort(-np.nan_to_num(sim, nan=-2.0))
        score = sim
    else:
        dist = np.linalg.norm(mat - me, axis=1)
        order = np.argsort(dist)
        score = 1.0 / (1.0 + dist)  # 1 = identical
    results = []
    for i in order[:k]:
        row = pool.loc[others.index[i]]
        g = int(row["games"])
        results.append({
            "player_id": row["player_id"],
            "name": row["player_display_name"],
            "position": row["position"],
            "position_group": row["position_group"],
            "team": row.get("recent_team"),
            "games": g,
            "similarity": round(float(np.nan_to_num(score[i])), 4),
            "ppg_ppr": round(float(row["fantasy_points_ppr"]) / g, 2) if g else 0.0,
        })
    return results


__all__ = ["leaderboard", "percentiles", "similar_players", "scored_frame", "RADAR_AXES", "FANTASY_GROUPS"]
