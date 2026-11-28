"""Fantasy scoring: one set of defaults, presets, and a vectorised scorer.

The scoring keys are the owner's original ``PlayerStats`` parameter names, so
old ``scoring_params`` dicts keep working. Partial dicts are merged over the
defaults instead of raising ``KeyError``.

Each key maps to nflverse ``stats_player`` columns (see ``STAT_COLUMNS``).
With the default (full PPR) values the result equals nflverse's own
``fantasy_points_ppr`` column exactly; ``tests/test_nflverse_validation.py``
checks that on real data.
"""

from __future__ import annotations

import math
from typing import Mapping

import pandas as pd

# Owner's defaults (full PPR), plus ``td_special_teams`` which the original
# code had no source for. nflverse scores kick/punt return and other special
# teams TDs at 6, as do most PPR leagues, so it defaults to 6.
DEFAULT_SCORING: dict[str, float] = {
    "sack_score": 0.0,
    "receptions_score": 1.0,
    "fumble_score": -2.0,
    "interception_score": -2.0,
    "rushing_yards_score": 0.1,
    "passing_yards_score": 0.04,
    "receiving_yards_score": 0.1,
    "td_score_passing": 4.0,
    "td_receiving": 6.0,
    "td_rushing": 6.0,
    "conversion_score": 2.0,
    "td_special_teams": 6.0,
}

# Order of the owner's positional ``calculate_Points`` arguments.
POSITIONAL_ORDER: tuple[str, ...] = (
    "sack_score",
    "receptions_score",
    "fumble_score",
    "interception_score",
    "rushing_yards_score",
    "passing_yards_score",
    "receiving_yards_score",
    "td_score_passing",
    "td_receiving",
    "td_rushing",
    "conversion_score",
    "td_special_teams",
)

# Scoring key -> nflverse columns that are summed before multiplying.
STAT_COLUMNS: dict[str, tuple[str, ...]] = {
    "sack_score": ("sacks_suffered",),
    "receptions_score": ("receptions",),
    # Fumbles lost on sacks, runs and catches. nflverse's ``fumbles_lost_total``
    # also includes fumbles on returns etc., which nflverse does not score.
    "fumble_score": ("sack_fumbles_lost", "rushing_fumbles_lost", "receiving_fumbles_lost"),
    "interception_score": ("passing_interceptions",),
    "rushing_yards_score": ("rushing_yards",),
    "passing_yards_score": ("passing_yards",),
    "receiving_yards_score": ("receiving_yards",),
    "td_score_passing": ("passing_tds",),
    "td_receiving": ("receiving_tds",),
    "td_rushing": ("rushing_tds",),
    "conversion_score": (
        "passing_2pt_conversions",
        "rushing_2pt_conversions",
        "receiving_2pt_conversions",
    ),
    "td_special_teams": ("special_teams_tds",),
}

SCORING_LABELS: dict[str, str] = {
    "passing_yards_score": "Per passing yard",
    "td_score_passing": "Passing TD",
    "interception_score": "Interception thrown",
    "sack_score": "Sack taken",
    "rushing_yards_score": "Per rushing yard",
    "td_rushing": "Rushing TD",
    "receptions_score": "Reception",
    "receiving_yards_score": "Per receiving yard",
    "td_receiving": "Receiving TD",
    "fumble_score": "Fumble lost",
    "conversion_score": "2-pt conversion",
    "td_special_teams": "Special teams TD",
}

PRESETS: dict[str, dict[str, float]] = {
    "ppr": dict(DEFAULT_SCORING),
    "half": {**DEFAULT_SCORING, "receptions_score": 0.5},
    "standard": {**DEFAULT_SCORING, "receptions_score": 0.0},
}

SCORING_COLUMNS: tuple[str, ...] = tuple(sorted({c for cols in STAT_COLUMNS.values() for c in cols}))


def merge_scoring(scoring_params: Mapping[str, float] | None = None, preset: str | None = None) -> dict[str, float]:
    """Return a full scoring dict: preset (default PPR) with overrides merged on top.

    Unknown keys and non-finite values raise ``ValueError`` (the original code
    silently scored 0 for typos via a swallowed ``KeyError``).
    """
    if preset is None:
        base = dict(DEFAULT_SCORING)
    else:
        key = preset.lower()
        if key not in PRESETS:
            raise ValueError(f"Unknown scoring preset {preset!r}; choose one of {sorted(PRESETS)}")
        base = dict(PRESETS[key])
    for key, value in (scoring_params or {}).items():
        if key not in DEFAULT_SCORING:
            raise ValueError(f"Unknown scoring key {key!r}; valid keys: {sorted(DEFAULT_SCORING)}")
        if value is None:
            continue
        value = float(value)
        if not math.isfinite(value):
            raise ValueError(f"Scoring value for {key!r} must be a finite number")
        base[key] = value
    return base


def stat_totals(df: pd.DataFrame) -> pd.DataFrame:
    """One column per scoring key: the summed nflverse stat it multiplies."""
    out = {}
    for key, cols in STAT_COLUMNS.items():
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise KeyError(f"Data is missing column(s) {missing} needed for {key!r}")
        out[key] = df[list(cols)].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1)
    return pd.DataFrame(out, index=df.index)


def fantasy_points(df: pd.DataFrame, scoring_params: Mapping[str, float] | None = None, preset: str | None = None) -> pd.Series:
    """Fantasy points for every row of an nflverse stats frame (season or weekly)."""
    scoring = merge_scoring(scoring_params, preset)
    totals = stat_totals(df)
    points = sum(totals[key] * weight for key, weight in scoring.items())
    if not isinstance(points, pd.Series):  # empty frame
        points = pd.Series(0.0, index=df.index)
    return points.astype(float).round(4)
