"""PlayerData: season and weekly player stats from stored nflverse files.

Replaces the original scraper (pro-football-reference, footballdb,
teamrankings). Everything is keyed on nflverse ``player_id``; names are only
used for display and lookup, never for joining.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from . import store

# Columns that are identifiers/labels, never numeric.
ID_COLUMNS = (
    "player_id", "player_name", "player_display_name", "position", "position_group",
    "headshot_url", "season_type", "recent_team", "team", "opponent_team", "game_id",
)
# Ratio/share columns: averaging (games-weighted) is right for these, summing is not.
RATE_COLUMNS = (
    "pacr", "racr", "target_share", "air_yards_share", "wopr", "passing_cpoe", "fg_pct", "pat_pct",
)
FANTASY_GROUPS = ("QB", "RB", "WR", "TE")

_NUMBER_JUNK = re.compile(r"[,\s]")


def to_number(series: pd.Series) -> pd.Series:
    """Parse numbers that may arrive as text ("1,234", " 4.5 ").

    Thousands separators and whitespace are removed; decimal points are kept.
    (The original code stripped *periods* instead, turning a 4.5 rushing
    average into 45, and left commas in receiving yards so 1,000+ yard
    receivers parsed as NaN and scored 0 yard points.)
    """
    if pd.api.types.is_numeric_dtype(series):
        return series
    cleaned = series.astype("string").str.replace(_NUMBER_JUNK, "", regex=True)
    return pd.to_numeric(cleaned, errors="coerce")


def normalize_frame(df: pd.DataFrame, keys: Iterable[str]) -> pd.DataFrame:
    """Clean a raw stats frame: drop rows without player_id, parse numbers, and
    collapse duplicate rows for the same key (e.g. one row per team for a
    traded player) by summing counting stats, so nobody is double counted."""
    keys = list(keys)
    df = df.copy()
    if "player_id" not in df.columns:
        raise KeyError("stats data has no 'player_id' column")
    df = df[df["player_id"].notna() & (df["player_id"].astype("string").str.strip() != "")]
    for col in df.columns:
        if col in ID_COLUMNS or col.endswith("_list") or col.endswith("_distance"):
            continue
        parsed = to_number(df[col])
        # Only convert columns that really are numeric (all non-empty values parse).
        if parsed.notna().sum() >= df[col].notna().sum() * 0.99:
            df[col] = parsed
    if df.duplicated(keys).any():
        df = _collapse_duplicates(df, keys)
    return df.reset_index(drop=True)


def _collapse_duplicates(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    numeric = [c for c in df.columns if c not in keys and pd.api.types.is_numeric_dtype(df[c])]
    rate = [c for c in numeric if c in RATE_COLUMNS]
    summed = [c for c in numeric if c not in RATE_COLUMNS and not c.endswith("_long")]
    longest = [c for c in numeric if c.endswith("_long")]
    other = [c for c in df.columns if c not in keys and c not in numeric]
    grouped = df.groupby(keys, sort=False, dropna=False)
    parts = [grouped[summed].sum(min_count=1)]
    if longest:
        parts.append(grouped[longest].max())
    if rate:
        weight = df["games"] if "games" in df.columns else pd.Series(1.0, index=df.index)
        weighted = df[rate].mul(weight, axis=0).assign(_w=weight)
        sums = weighted.groupby([df[k] for k in keys], sort=False, dropna=False).sum(min_count=1)
        parts.append(sums[rate].div(sums["_w"].replace(0, np.nan), axis=0))
    if other:
        parts.append(grouped[other].last())  # e.g. recent_team = the latest team
    out = pd.concat(parts, axis=1).reset_index()
    return out[[c for c in df.columns if c in out.columns]]


def _read(path: Path) -> pd.DataFrame:
    if path.suffix == ".csv":
        return pd.read_csv(path, low_memory=False)
    return pd.read_parquet(path)


class PlayerData:
    """Season totals (``final_data``) and weekly rows (``weekly``) for one or more seasons.

    ``PlayerData()`` loads the configured seasons (current season plus the two
    before it) from ``NFL_DATA_DIR`` (default ``./data``), as written by
    ``python -m nfl_players.refresh``. ``final_data`` is the current season,
    with ``Player`` and ``Position`` columns kept for the old API.
    """

    def __init__(
        self,
        season: int | None = None,
        data_dir: str | os.PathLike | None = None,
        seasons: Iterable[int] | None = None,
        *,
        reg: pd.DataFrame | None = None,
        week: pd.DataFrame | None = None,
    ):
        if reg is not None:
            frames_reg, frames_week = [reg], [week] if week is not None else []
        else:
            root = store.data_dir(data_dir)
            if seasons is None:
                configured, cur = store.configured_seasons()
                seasons = [s for s in configured if store.find_season_file(root, "reg", s)]
                if season is None:
                    season = cur if cur in seasons else (max(seasons) if seasons else cur)
            seasons = sorted({int(s) for s in seasons} | ({int(season)} if season else set()))
            frames_reg, frames_week = [], []
            for s in seasons:
                reg_path = store.find_season_file(root, "reg", s)
                if reg_path is None:
                    raise FileNotFoundError(
                        f"No stored stats for season {s} in {root}. "
                        "Run `python -m nfl_players.refresh --once` to download them."
                    )
                frames_reg.append(_read(reg_path))
                week_path = store.find_season_file(root, "week", s)
                if week_path is not None:
                    frames_week.append(_read(week_path))
        season_data = normalize_frame(pd.concat(frames_reg, ignore_index=True), ["player_id", "season"])
        if "season_type" in season_data.columns:
            season_data = season_data[season_data["season_type"].fillna("REG") == "REG"]
        self.season_data = self._with_aliases(season_data).reset_index(drop=True)

        if frames_week:
            weekly = normalize_frame(pd.concat(frames_week, ignore_index=True), ["player_id", "season", "week"])
            if "season_type" in weekly.columns:
                weekly = weekly[weekly["season_type"].fillna("REG") == "REG"]
            self.weekly = weekly.reset_index(drop=True)
        else:
            self.weekly = pd.DataFrame(columns=["player_id", "season", "week"])

        self.seasons = sorted(int(s) for s in self.season_data["season"].dropna().unique())
        self.season = int(season) if season else (max(self.seasons) if self.seasons else None)

    @classmethod
    def from_frames(cls, reg: pd.DataFrame, week: pd.DataFrame | None = None, season: int | None = None) -> "PlayerData":
        """Build from in-memory frames (tests, notebooks, other CSV sources)."""
        return cls(season=season, reg=reg, week=week)

    @staticmethod
    def _with_aliases(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        name = df["player_display_name"] if "player_display_name" in df.columns else df.get("player_name")
        df["Player"] = name
        df["Position"] = df.get("position")
        if "games" in df.columns:
            df["games"] = df["games"].fillna(0).astype(int)
        return df

    # Back-compat: the original class exposed the merged table as ``final_data``.
    @property
    def final_data(self) -> pd.DataFrame:
        return self.season_frame(self.season)

    def season_frame(self, season: int | None = None) -> pd.DataFrame:
        season = int(season) if season is not None else self.season
        return self.season_data[self.season_data["season"] == season]

    def fantasy_frame(self, season: int | None = None, groups: Iterable[str] = FANTASY_GROUPS) -> pd.DataFrame:
        df = self.season_frame(season)
        return df[df["position_group"].isin(list(groups))]

    def weekly_for(self, player_id: str, season: int | None = None) -> pd.DataFrame:
        season = int(season) if season is not None else self.season
        w = self.weekly
        return w[(w["player_id"] == player_id) & (w["season"] == season)].sort_values("week")

    def max_week(self, season: int | None = None) -> int:
        season = int(season) if season is not None else self.season
        w = self.weekly[self.weekly["season"] == season]
        return int(w["week"].max()) if len(w) else 0

    def find(self, query: str, season: int | None = None) -> pd.DataFrame:
        """Rows whose player_id equals ``query`` or whose name matches it (case-insensitive)."""
        df = self.season_frame(season)
        q = str(query).strip()
        by_id = df[df["player_id"] == q]
        if len(by_id):
            return by_id
        ql = q.casefold()
        exact = df[(df["player_display_name"].str.casefold() == ql) | (df["player_name"].str.casefold() == ql)]
        if len(exact):
            return exact
        # Tolerate the suffixes the original scraper stripped ("Jr.", "II", ...).
        simple = df["player_display_name"].str.casefold().str.replace(r"[.\s]+(jr|sr|ii|iii|iv|v)\.?$", "", regex=True)
        return df[simple == re.sub(r"[.\s]+(jr|sr|ii|iii|iv|v)\.?$", "", ql)]

    def search(self, q: str = "", season: int | None = None, position: str | None = None, limit: int = 20,
               groups: Iterable[str] = FANTASY_GROUPS) -> pd.DataFrame:
        df = self.fantasy_frame(season, groups)
        if position:
            df = df[(df["position_group"] == position) | (df["position"] == position)]
        q = (q or "").strip().casefold()
        if q:
            names = df["player_display_name"].str.casefold()
            mask = names.str.contains(q, regex=False) | df["player_name"].str.casefold().str.contains(q, regex=False)
            df = df[mask].assign(_starts=names[mask].str.startswith(q))
            df = df.sort_values(["_starts", "fantasy_points_ppr"], ascending=[False, False]).drop(columns="_starts")
        else:
            df = df.sort_values("fantasy_points_ppr", ascending=False)
        return df.head(limit)
