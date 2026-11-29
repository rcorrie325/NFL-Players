"""FastAPI service for the comparison app.

All scoring goes through ``PlayerStats`` / ``nfl_players.scoring``; this module
only validates input and shapes JSON. There is no database and no SQL: the
stored nflverse files are loaded into pandas and reloaded when the refresh
job swaps in a new version.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import __version__, analysis, store
from ..data import FANTASY_GROUPS, PlayerData
from ..scoring import DEFAULT_SCORING, POSITIONAL_ORDER, PRESETS, SCORING_LABELS, merge_scoring
from ..stats import PlayerNotFoundError, PlayerStats, consistency

log = logging.getLogger("nfl_players.api")

PLAYER_ID = r"^[A-Za-z0-9-]{1,24}$"
MAX_COMPARE = 4
MAX_TEAM = 12
ATTRIBUTION = {
    "text": "Data: nflverse (CC-BY-4.0)",
    "source_url": "https://github.com/nflverse/nflverse-data",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
}
Position = Literal["QB", "RB", "WR", "TE"]
DEFAULT_HOME_URL = "https://ravicorrie.com/projects/nfl"


def home_url() -> str:
    """The header's back link (NFL_HOME_URL); only http(s) URLs are accepted."""
    url = os.environ.get("NFL_HOME_URL", DEFAULT_HOME_URL).strip()
    return url if url.startswith(("https://", "http://")) else DEFAULT_HOME_URL


# ---- data hub: loads stored data, reloads after a refresh ------------------
class DataHub:
    def __init__(self, root: Path, check_every: float = 30.0):
        self.root = root
        self.check_every = check_every
        self._lock = threading.Lock()
        self._data: PlayerData | None = None
        self._signature = None
        self._checked = 0.0
        self.error: str | None = None

    def _current_signature(self):
        sig = []
        for season in store.available_seasons(self.root):
            link = store.current_dir(self.root, season)
            target = os.readlink(link) if link.is_symlink() else None
            files = [store.find_season_file(self.root, k, season) for k in store.KINDS]
            sig.append((season, target, tuple((str(f), f.stat().st_mtime_ns) for f in files if f)))
        return tuple(sig)

    def get(self) -> PlayerData:
        now = time.monotonic()
        if self._data is None or now - self._checked > self.check_every:
            with self._lock:
                if self._data is None or now - self._checked > self.check_every:
                    self._checked = now
                    sig = self._current_signature()
                    if sig != self._signature or self._data is None:
                        seasons = [s for s, *_ in sig]
                        try:
                            if not seasons:
                                raise FileNotFoundError(f"no stored seasons in {self.root}; the refresh job has not run yet")
                            self._data = PlayerData(seasons=seasons, season=max(seasons), data_dir=self.root)
                            self._signature = sig
                            self.error = None
                            log.info("loaded seasons %s", seasons)
                        except Exception as exc:  # keep serving what we had
                            self.error = f"{exc.__class__.__name__}: {exc}"
                            log.error("data load failed: %s", self.error)
        if self._data is None:
            raise HTTPException(503, detail=f"Data not available yet: {self.error}")
        return self._data


ROOT = store.data_dir()
hub = DataHub(ROOT, float(os.environ.get("NFL_RELOAD_SECONDS", 30)))

app = FastAPI(title="NFL Players compare API", version=__version__, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if not request.url.path.startswith("/api/docs"):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; "
            "frame-ancestors 'self' https://ravicorrie.com https://*.ravicorrie.com",
        )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store" if request.url.path == "/api/health" else "public, max-age=300")
    return response


@app.exception_handler(PlayerNotFoundError)
async def not_found_handler(_request, exc):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


# ---- shared helpers ---------------------------------------------------------
def season_or_default(pdata: PlayerData, season: int | None) -> int:
    if season is None:
        return pdata.season
    if season not in pdata.seasons:
        raise HTTPException(404, detail=f"Season {season} not available; have {pdata.seasons}")
    return season


class Scoring(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: Literal["ppr", "half", "standard"] = "ppr"
    overrides: dict[str, float] = Field(default_factory=dict)

    @field_validator("overrides")
    @classmethod
    def known_keys(cls, v):
        bad = [k for k in v if k not in DEFAULT_SCORING]
        if bad:
            raise ValueError(f"unknown scoring keys {bad}")
        for k, val in v.items():
            if not np.isfinite(val) or abs(val) > 100:
                raise ValueError(f"{k} must be a finite number between -100 and 100")
        return v

    def resolve(self) -> dict[str, float]:
        return merge_scoring(self.overrides, self.preset)


def _make_scoring_dependency():
    """GET endpoints take ``preset`` plus any scoring key as an optional query param."""
    import inspect

    params = [inspect.Parameter("preset", inspect.Parameter.KEYWORD_ONLY, default=Query("ppr"),
                                annotation=Literal["ppr", "half", "standard"])]
    for key in POSITIONAL_ORDER:
        params.append(inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY,
                                        default=Query(None, ge=-100, le=100), annotation=float | None))

    def dep(**kwargs) -> Scoring:
        preset = kwargs.pop("preset")
        return Scoring(preset=preset, overrides={k: v for k, v in kwargs.items() if v is not None})

    dep.__signature__ = inspect.Signature(params)
    return dep


scoring_dep = _make_scoring_dependency()


def player_summary(row) -> dict:
    games = int(row["games"])
    return {
        "player_id": row["player_id"],
        "name": row["player_display_name"],
        "short_name": row["player_name"],
        "position": row["position"],
        "position_group": row["position_group"],
        "team": row.get("recent_team"),
        "games": games,
        "season": int(row["season"]),
    }


def get_stats(pdata: PlayerData, player_id: str, season: int) -> PlayerStats:
    df = pdata.season_frame(season)
    if not (df["player_id"] == player_id).any():
        raise PlayerNotFoundError(f"Player {player_id} not found in season {season}")
    return PlayerStats(player_id, pdata, season)


STAT_ROWS = [  # key, label, nflverse columns (summed), per-game?
    ("games", "Games", ("games",)),
    ("points", "Fantasy points", None),
    ("ppg", "Points / game", None),
    ("passing_yards", "Pass yards", ("passing_yards",)),
    ("passing_tds", "Pass TD", ("passing_tds",)),
    ("passing_interceptions", "Interceptions", ("passing_interceptions",)),
    ("carries", "Carries", ("carries",)),
    ("rushing_yards", "Rush yards", ("rushing_yards",)),
    ("rushing_tds", "Rush TD", ("rushing_tds",)),
    ("targets", "Targets", ("targets",)),
    ("receptions", "Receptions", ("receptions",)),
    ("receiving_yards", "Rec. yards", ("receiving_yards",)),
    ("receiving_tds", "Rec. TD", ("receiving_tds",)),
    ("fumbles_lost", "Fumbles lost", ("sack_fumbles_lost", "rushing_fumbles_lost", "receiving_fumbles_lost")),
]
LOWER_IS_BETTER = {"passing_interceptions", "fumbles_lost"}


def stat_line(ps: PlayerStats, scoring: dict) -> dict:
    row = ps.row
    games = ps.get_games_played()
    totals, per_game = {}, {}
    for key, _label, cols in STAT_ROWS:
        if cols is None:
            continue
        val = float(sum(float(row.get(c, 0) or 0) for c in cols))
        totals[key] = val
        if key != "games":
            per_game[key] = round(val / games, 2) if games else 0.0
    total = ps.total_points(scoring)
    totals["points"] = round(total, 2)
    totals["ppg"] = round(ps.points_per_game(scoring), 2)
    return {"totals": totals, "per_game": per_game}


def weekly_series(ps: PlayerStats, scoring: dict, max_week: int) -> list[dict]:
    weeks = ps.weekly_points(scoring)
    by_week = {int(r.week): r for r in weeks.itertuples()}
    out = []
    for wk in range(1, max_week + 1):
        r = by_week.get(wk)
        out.append({"week": wk, "points": None if r is None else round(float(r.points), 2),
                    "opponent": None if r is None else r.opponent_team})
    return out


# ---- endpoints --------------------------------------------------------------
@app.get("/api/health")
def health():
    try:
        pdata = hub.get()
        return {"status": "ok", "seasons": pdata.seasons, "data_as_of": store.read_state(ROOT).get("data_as_of")}
    except HTTPException as exc:
        return JSONResponse(status_code=503, content={"status": "no-data", "detail": exc.detail})


@app.get("/api/meta")
def meta():
    pdata = hub.get()
    state = store.read_state(ROOT)
    seasons = []
    for s in sorted(pdata.seasons, reverse=True):
        m = store.version_meta(ROOT, s)
        st = state.get("seasons", {}).get(str(s), {})
        seasons.append({
            "season": s, "data_as_of": m.get("data_as_of") or st.get("data_as_of"), "max_week": pdata.max_week(s),
            "frozen": st.get("frozen", s < pdata.season), "players": int(len(pdata.fantasy_frame(s))),
        })
    return {
        "current_season": pdata.season,
        "seasons": seasons,
        "data_as_of": state.get("data_as_of") or (seasons[0]["data_as_of"] if seasons else None),
        "last_checked": state.get("last_checked"),
        "last_run_ok": state.get("last_run_ok"),
        "attribution": ATTRIBUTION,
        "positions": list(FANTASY_GROUPS),
        "scoring": {"default": DEFAULT_SCORING, "presets": PRESETS, "labels": SCORING_LABELS, "order": list(POSITIONAL_ORDER)},
        "limits": {"compare_max": MAX_COMPARE, "team_max": MAX_TEAM},
        "bench_rule": {"factor": 0.5, "min": 9.0},
        "home_url": home_url(),
        "version": __version__,
    }


@app.get("/api/players")
def search_players(
    q: Annotated[str, Query(max_length=60)] = "",
    position: Position | None = None,
    season: Annotated[int | None, Query(ge=1999, le=2100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    pdata = hub.get()
    season = season_or_default(pdata, season)
    rows = pdata.search(q, season=season, position=position, limit=limit)
    out = []
    for _, r in rows.iterrows():
        s = player_summary(r)
        s["ppg_ppr"] = round(float(r["fantasy_points_ppr"]) / s["games"], 2) if s["games"] else 0.0
        out.append(s)
    return {"season": season, "results": out}


@app.get("/api/players/{player_id}")
def player_detail(
    player_id: Annotated[str, PathParam(pattern=PLAYER_ID)],
    season: Annotated[int | None, Query(ge=1999, le=2100)] = None,
    scoring: Scoring = Depends(scoring_dep),
):
    pdata = hub.get()
    season = season_or_default(pdata, season)
    ps = get_stats(pdata, player_id, season)
    sc = scoring.resolve()
    series = weekly_series(ps, sc, pdata.max_week(season))
    pts = [w["points"] for w in series if w["points"] is not None]
    return {
        "season": season, "scoring": sc, "player": player_summary(ps.row), **stat_line(ps, sc),
        "weekly": series, "consistency": vars(consistency(pts, ps.position_group)),
        "seasons_available": [s for s in pdata.seasons if (pdata.season_frame(s)["player_id"] == player_id).any()],
    }


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season: int | None = Field(None, ge=1999, le=2100)
    player_ids: list[Annotated[str, Field(pattern=PLAYER_ID)]] = Field(min_length=2, max_length=MAX_COMPARE)
    scoring: Scoring = Field(default_factory=Scoring)

    @field_validator("player_ids")
    @classmethod
    def unique(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("player_ids must be distinct")
        return v


@app.post("/api/compare")
def compare(req: CompareRequest):
    pdata = hub.get()
    season = season_or_default(pdata, req.season)
    sc = req.scoring.resolve()
    players = [get_stats(pdata, pid, season) for pid in req.player_ids]
    max_week = pdata.max_week(season)
    pct = analysis.percentiles(pdata, season, [p.player_id for p in players], sc)
    out_players = []
    for ps in players:
        series = weekly_series(ps, sc, max_week)
        pts = [w["points"] for w in series if w["points"] is not None]
        out_players.append({
            **player_summary(ps.row), **stat_line(ps, sc), "weekly": series,
            "consistency": vars(consistency(pts, ps.position_group)), "radar": pct.get(ps.player_id),
        })
    rows = []
    for key, label, _cols in STAT_ROWS:
        for basis in ("totals", "per_game"):
            if basis == "per_game" and key in ("games", "points", "ppg"):
                continue
            values = [p[basis].get(key) for p in out_players]
            rows.append({"key": key, "basis": basis, "label": label, "values": values,
                         "better": "low" if key in LOWER_IS_BETTER else "high"})
    return {
        "season": season, "scoring": sc, "max_week": max_week, "players": out_players, "rows": rows,
        "summary": PlayerStats.compare_players(*players, scoring_params=sc), "radar_axes": list(analysis.RADAR_AXES),
    }


class TeamSide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    player_ids: list[Annotated[str, Field(pattern=PLAYER_ID)]] = Field(min_length=1, max_length=MAX_TEAM)
    starters: list[Annotated[str, Field(pattern=PLAYER_ID)]] = Field(default_factory=list, max_length=MAX_TEAM)


class TeamCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season: int | None = Field(None, ge=1999, le=2100)
    team1: TeamSide
    team2: TeamSide
    bench_rule: bool = False
    scoring: Scoring = Field(default_factory=Scoring)


@app.post("/api/team-compare")
def team_compare(req: TeamCompareRequest):
    pdata = hub.get()
    season = season_or_default(pdata, req.season)
    sc = req.scoring.resolve()
    sides = []
    for side in (req.team1, req.team2):
        group = [get_stats(pdata, pid, season) for pid in dict.fromkeys(side.player_ids)]
        sides.append(PlayerStats.group_points(group, sc, side.starters, bench_rule=req.bench_rule))
    diff = round(sides[0]["total"] - sides[1]["total"], 2)
    label = "Group" if req.bench_rule else "Team"
    message = PlayerStats._lead_message(sides[0]["total"], sides[1]["total"], label)
    return {"season": season, "scoring": sc, "bench_rule": req.bench_rule, "team1": sides[0], "team2": sides[1],
            "difference": diff, "message": message}


@app.get("/api/similar/{player_id}")
def similar(
    player_id: Annotated[str, PathParam(pattern=PLAYER_ID)],
    season: Annotated[int | None, Query(ge=1999, le=2100)] = None,
    k: Annotated[int, Query(ge=1, le=20)] = 5,
    metric: Literal["cosine", "euclidean"] = "cosine",
    min_games: Annotated[int, Query(ge=1, le=17)] = analysis.DEFAULT_MIN_GAMES,
):
    pdata = hub.get()
    season = season_or_default(pdata, season)
    ps = get_stats(pdata, player_id, season)
    return {"season": season, "player": player_summary(ps.row), "metric": metric,
            "features": list(analysis.SIMILARITY_FEATURES.get(ps.position_group, ())),
            "results": analysis.similar_players(pdata, player_id, season, k, metric, min_games)}


@app.get("/api/leaderboard")
def leaderboard(
    season: Annotated[int | None, Query(ge=1999, le=2100)] = None,
    position: Position | None = None,
    sort: Literal["points", "ppg"] = "points",
    min_games: Annotated[int, Query(ge=1, le=17)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    scoring: Scoring = Depends(scoring_dep),
):
    pdata = hub.get()
    season = season_or_default(pdata, season)
    sc = scoring.resolve()
    df = analysis.leaderboard(pdata, season, sc, position, sort, min_games, limit)
    results = []
    for _, r in df.iterrows():
        s = player_summary(r)
        s.update(rank=int(r["rank"]), points=round(float(r["points"]), 2), ppg=round(float(r["ppg"]), 2),
                 nflverse_ppr=round(float(r["fantasy_points_ppr"]), 2))
        results.append(s)
    return {"season": season, "scoring": sc, "position": position, "sort": sort, "results": results}


# ---- static front end (same origin) ----------------------------------------
WEB_DIST = Path(os.environ.get("NFL_WEB_DIST", Path(__file__).resolve().parents[2] / "web" / "dist"))

if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (WEB_DIST / path).resolve()
        if path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})
