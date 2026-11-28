"""On-disk layout of the stored nflverse data.

::

    <data_dir>/
      state.json                     # written by the refresh job (atomic replace)
      seasons/<season>/
        current -> versions/<id>     # symlink, swapped atomically
        versions/<id>/
          stats_player_reg_<season>.parquet
          stats_player_week_<season>.parquet
          meta.json                  # asset updated_at, row counts, fetched_at

For quick local use, flat files ``<data_dir>/stats_player_{reg,week}_<season>.parquet``
(or ``.csv``) are also accepted.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

DEFAULT_DATA_DIR = "data"
KINDS = ("reg", "week")


def data_dir(path: str | os.PathLike | None = None) -> Path:
    return Path(path or os.environ.get("NFL_DATA_DIR") or DEFAULT_DATA_DIR)


def asset_name(kind: str, season: int, ext: str = "parquet") -> str:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    return f"stats_player_{kind}_{int(season)}.{ext}"


def season_dir(root: Path, season: int) -> Path:
    return root / "seasons" / str(int(season))


def current_dir(root: Path, season: int) -> Path:
    return season_dir(root, season) / "current"


def find_season_file(root: Path, kind: str, season: int) -> Path | None:
    """Path of the file for (kind, season), or None if there is none."""
    candidates = [current_dir(root, season) / asset_name(kind, season)]
    candidates += [root / asset_name(kind, season, ext) for ext in ("parquet", "csv")]
    for path in candidates:
        if path.is_file():
            return path
    return None


def available_seasons(root: Path) -> list[int]:
    seasons = set()
    base = root / "seasons"
    if base.is_dir():
        for child in base.iterdir():
            if child.name.isdigit() and find_season_file(root, "reg", int(child.name)):
                seasons.add(int(child.name))
    if root.is_dir():
        for child in root.glob("stats_player_reg_*.*"):
            stem = child.name.split(".")[0].rsplit("_", 1)[-1]
            if stem.isdigit():
                seasons.add(int(stem))
    return sorted(seasons)


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True))
    os.replace(tmp, path)


def read_state(root: Path) -> dict:
    return read_json(root / "state.json")


def version_meta(root: Path, season: int) -> dict:
    return read_json(current_dir(root, season) / "meta.json")


def current_season(today: dt.date | None = None) -> int:
    """NFL season year: September starts a new season; Jan-Aug belong to the previous one."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    return today.year if today.month >= 9 else today.year - 1


def configured_seasons(today: dt.date | None = None) -> tuple[list[int], int]:
    """(seasons, current) from NFL_SEASONS / NFL_CURRENT_SEASON, else the current season and the two before it."""
    cur_env = os.environ.get("NFL_CURRENT_SEASON")
    cur = int(cur_env) if cur_env else current_season(today)
    env = os.environ.get("NFL_SEASONS")
    seasons = sorted({int(s) for s in env.split(",") if s.strip()}) if env else [cur - 2, cur - 1, cur]
    return seasons, cur
