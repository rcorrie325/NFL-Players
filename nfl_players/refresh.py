"""Refresh job: keep the stored nflverse player stats up to date.

    python -m nfl_players.refresh --once     # one pass, exit code 0/1
    python -m nfl_players.refresh --loop     # run now, then on the schedule

Each pass:
1. Reads the ``stats_player`` release's asset list from the GitHub API with a
   conditional GET (If-None-Match). If the API is unavailable it falls back to
   conditional GETs on the asset download URLs.
2. Past seasons are frozen: downloaded once, then never touched again.
   Only the current season is checked for updates.
3. A changed file is downloaded (If-None-Match / If-Modified-Since), then
   validated: required columns, the right season, a row-count floor, and no
   more than 5% fewer rows than the version it replaces.
4. Valid files go into a new versions/<id>/ directory and the season's
   ``current`` symlink is swapped atomically. On any failure the previous
   version stays in place and the error is recorded in state.json.

Re-running is safe (idempotent): unchanged upstream files cause no writes
except the ``last_checked`` timestamp.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import shutil
import sys
import time
from pathlib import Path

import httpx
import pandas as pd

from . import store

log = logging.getLogger("nfl_players.refresh")

RELEASE_API = "https://api.github.com/repos/nflverse/nflverse-data/releases/tags/stats_player"
DOWNLOAD_BASE = "https://github.com/nflverse/nflverse-data/releases/download/stats_player"
USER_AGENT = "nfl-players-refresh/2.0 (+https://github.com/rcorrie325/NFL-Players)"
MAX_BYTES = 64 * 1024 * 1024
KEEP_VERSIONS = 3
MAX_SHRINK = 0.05

COMMON_REQUIRED = (
    "player_id", "player_display_name", "player_name", "position", "position_group", "season",
    "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered",
    "sack_fumbles_lost", "passing_2pt_conversions", "carries", "rushing_yards", "rushing_tds",
    "rushing_fumbles_lost", "rushing_2pt_conversions", "receptions", "targets", "receiving_yards",
    "receiving_tds", "receiving_fumbles_lost", "receiving_2pt_conversions", "special_teams_tds",
    "fantasy_points", "fantasy_points_ppr",
)
REQUIRED = {
    "reg": COMMON_REQUIRED + ("games", "recent_team"),
    "week": COMMON_REQUIRED + ("week", "team", "season_type"),
}
ROW_FLOOR = {"reg": int(os.environ.get("NFL_MIN_ROWS_REG", 300)), "week": int(os.environ.get("NFL_MIN_ROWS_WEEK", 300))}


class ValidationError(Exception):
    pass


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def validate(path: Path, kind: str, season: int, previous_rows: int | None) -> int:
    """Raise ValidationError unless the file looks like a complete stats file; return row count."""
    try:
        df = pd.read_parquet(path)
    except Exception as exc:  # corrupt / not parquet (e.g. an HTML error page)
        raise ValidationError(f"{path.name}: unreadable parquet ({exc.__class__.__name__}: {exc})") from exc
    missing = [c for c in REQUIRED[kind] if c not in df.columns]
    if missing:
        raise ValidationError(f"{path.name}: missing required columns {missing}")
    seasons = set(pd.to_numeric(df["season"], errors="coerce").dropna().astype(int).unique())
    if seasons != {season}:
        raise ValidationError(f"{path.name}: expected season {season}, found {sorted(seasons)}")
    rows = len(df)
    if rows < ROW_FLOOR[kind]:
        raise ValidationError(f"{path.name}: only {rows} rows (floor {ROW_FLOOR[kind]})")
    if previous_rows and rows < previous_rows * (1 - MAX_SHRINK):
        raise ValidationError(f"{path.name}: {rows} rows is >{MAX_SHRINK:.0%} fewer than the current {previous_rows}")
    if df["player_id"].notna().sum() < rows * 0.9:
        raise ValidationError(f"{path.name}: too many rows without player_id")
    return rows


class Refresher:
    def __init__(self, root: Path, seasons: list[int], current: int, client: httpx.Client | None = None,
                 release_api: str = RELEASE_API, download_base: str = DOWNLOAD_BASE, force: bool = False):
        self.root = root
        self.seasons = seasons
        self.current = current
        self.release_api = release_api
        self.download_base = download_base.rstrip("/")
        self.force = force
        self.client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=httpx.Timeout(60.0, connect=15.0)
        )
        self.state = store.read_state(root)
        self.state.setdefault("seasons", {})
        self.state.setdefault("assets", {})

    # ---- upstream metadata -------------------------------------------------
    def release_assets(self) -> dict[str, dict] | None:
        """Asset name -> {updated_at, size, url}; None if the API could not be used."""
        headers = {"Accept": "application/vnd.github+json"}
        cached = self.state.get("release")
        if cached and cached.get("etag") and not self.force:
            headers["If-None-Match"] = cached["etag"]
        try:
            resp = self.client.get(self.release_api, headers=headers)
        except httpx.HTTPError as exc:
            log.warning("release API unreachable: %s", exc)
            return None
        if resp.status_code == 304 and cached:
            log.info("release metadata unchanged (304)")
            return cached["assets"]
        if resp.status_code != 200:
            log.warning("release API returned HTTP %s", resp.status_code)
            return None
        try:
            assets = {
                a["name"]: {"updated_at": a["updated_at"], "size": a["size"], "url": a["browser_download_url"]}
                for a in resp.json()["assets"]
                if a["name"].startswith("stats_player_") and a["name"].endswith(".parquet")
            }
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("release API response not understood: %s", exc)
            return None
        self.state["release"] = {"etag": resp.headers.get("etag"), "assets": assets}
        return assets

    # ---- downloads -------------------------------------------------------
    def download(self, name: str, url: str, dest: Path, conditional: bool = True) -> bool:
        """Download to ``dest``. Returns False on 304 (unchanged); raises on errors."""
        prev = self.state["assets"].get(name, {})
        headers = {}
        if conditional and not self.force and prev:
            if prev.get("etag"):
                headers["If-None-Match"] = prev["etag"]
            if prev.get("last_modified"):
                headers["If-Modified-Since"] = prev["last_modified"]
        with self.client.stream("GET", url, headers=headers) as resp:
            log.info("GET %s -> %s", name, resp.status_code)
            if resp.status_code == 304:
                return False
            if resp.status_code != 200:
                raise httpx.HTTPStatusError(f"HTTP {resp.status_code} for {name}", request=resp.request, response=resp)
            size = 0
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValidationError(f"{name}: larger than {MAX_BYTES} bytes")
                    fh.write(chunk)
            self._pending_asset_headers = {
                "etag": resp.headers.get("etag"), "last_modified": resp.headers.get("last-modified"),
            }
        return True

    # ---- one season --------------------------------------------------------
    def refresh_season(self, season: int, assets: dict | None) -> str:
        """Returns 'frozen', 'unchanged', 'updated' or raises."""
        cur_link = store.current_dir(self.root, season)
        has_current = cur_link.exists()
        if has_current and season < self.current and not self.force:
            return "frozen"
        names = {kind: store.asset_name(kind, season) for kind in store.KINDS}
        prev_meta = store.version_meta(self.root, season) if has_current else {}

        if assets is not None:
            missing = [n for n in names.values() if n not in assets]
            if missing:
                raise ValidationError(f"upstream has no {missing} yet")
            if has_current and not self.force and all(
                prev_meta.get("files", {}).get(n, {}).get("updated_at") == assets[n]["updated_at"] for n in names.values()
            ):
                return "unchanged"

        versions = store.season_dir(self.root, season) / "versions"
        versions.mkdir(parents=True, exist_ok=True)
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        staging = versions / f".staging-{stamp}-{os.getpid()}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        try:
            files_meta, changed, new_headers = {}, False, {}
            for kind, name in names.items():
                url = assets[name]["url"] if assets else f"{self.download_base}/{name}"
                dest = staging / name
                self._pending_asset_headers = {}
                got = (not has_current) or self.force or assets is None or \
                    prev_meta.get("files", {}).get(name, {}).get("updated_at") != assets[name]["updated_at"]
                if got:
                    got = self.download(name, url, dest, conditional=has_current)
                if not got:  # unchanged: reuse the current file (hard link, no copy)
                    if not has_current:
                        raise ValidationError(f"{name}: server said unchanged but there is no local copy")
                    os.link(cur_link / name, dest)
                    files_meta[name] = prev_meta["files"][name]
                    continue
                changed = True
                prev_rows = prev_meta.get("files", {}).get(name, {}).get("rows")
                rows = validate(dest, kind, season, prev_rows)
                updated_at = assets[name]["updated_at"] if assets else iso(utcnow())
                files_meta[name] = {"rows": rows, "updated_at": updated_at, "bytes": dest.stat().st_size}
                new_headers[name] = dict(self._pending_asset_headers, updated_at=updated_at)
            if not changed:
                shutil.rmtree(staging)
                return "unchanged"
            data_as_of = max(f["updated_at"] for f in files_meta.values())
            store.write_json_atomic(staging / "meta.json", {
                "season": season, "fetched_at": iso(utcnow()), "data_as_of": data_as_of, "files": files_meta,
            })
            final = versions / stamp
            if final.exists():
                final = versions / f"{stamp}-{os.getpid()}"
            os.rename(staging, final)
            self._swap(cur_link, final)
            self.state["assets"].update(new_headers)
            self._prune(versions, keep=final)
            return "updated"
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    @staticmethod
    def _swap(link: Path, target: Path) -> None:
        tmp = link.with_name(f".current.{os.getpid()}.tmp")
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        os.symlink(Path("versions") / target.name, tmp)
        os.replace(tmp, link)  # atomic on POSIX

    @staticmethod
    def _prune(versions: Path, keep: Path) -> None:
        dirs = sorted((d for d in versions.iterdir() if d.is_dir() and not d.name.startswith(".")), key=lambda d: d.name)
        for old in dirs[:-KEEP_VERSIONS]:
            if old != keep:
                shutil.rmtree(old, ignore_errors=True)
        for stale in versions.glob(".staging-*"):
            shutil.rmtree(stale, ignore_errors=True)

    # ---- whole pass --------------------------------------------------------
    def run(self) -> bool:
        started = utcnow()
        assets = self.release_assets()
        ok = True
        results = {}
        for season in self.seasons:
            entry = self.state["seasons"].setdefault(str(season), {})
            try:
                outcome = self.refresh_season(season, assets)
                entry.pop("last_error", None)
                entry["last_success"] = iso(utcnow())
                meta = store.version_meta(self.root, season)
                entry.update(data_as_of=meta.get("data_as_of"), version=os.readlink(store.current_dir(self.root, season)),
                             rows={k.split("_")[2]: v["rows"] for k, v in meta.get("files", {}).items()},
                             frozen=season < self.current)
            except Exception as exc:  # keep the last good version, record why
                ok = False
                outcome = "failed"
                entry["last_error"] = f"{iso(utcnow())} {exc.__class__.__name__}: {exc}"
                log.error("season %s refresh failed: %s", season, exc)
            entry["last_outcome"] = outcome
            results[season] = outcome
        self.state.update(
            last_checked=iso(started), last_run_ok=ok, current_season=self.current, seasons_configured=self.seasons,
            source="nflverse-data release 'stats_player' (CC-BY-4.0)",
        )
        cur = self.state["seasons"].get(str(self.current), {})
        if cur.get("data_as_of"):
            self.state["data_as_of"] = cur["data_as_of"]
        store.write_json_atomic(self.root / "state.json", self.state)
        log.info("refresh finished ok=%s %s", ok, results)
        return ok


# ---- schedule ---------------------------------------------------------------
RUN_HOUR_UTC = 10


def in_season(day: dt.date) -> bool:
    """September 1 through February 15 (regular season + playoffs)."""
    return day.month >= 9 or day.month == 1 or (day.month == 2 and day.day <= 15)


def next_run(now: dt.datetime) -> dt.datetime:
    """Daily at 10:00 UTC in season; otherwise weekly, Tuesdays 10:00 UTC."""
    candidate = now.replace(hour=RUN_HOUR_UTC, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += dt.timedelta(days=1)
    while not in_season(candidate.date()) and candidate.weekday() != 1:
        candidate += dt.timedelta(days=1)
    return candidate


def run_once(root: Path, force: bool = False) -> bool:
    seasons, current = store.configured_seasons()
    root.mkdir(parents=True, exist_ok=True)
    refresher = Refresher(
        root, seasons, current,
        release_api=os.environ.get("NFL_RELEASE_API", RELEASE_API),
        download_base=os.environ.get("NFL_DOWNLOAD_BASE", DOWNLOAD_BASE),
        force=force,
    )
    try:
        return refresher.run()
    finally:
        refresher.client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one refresh pass and exit (default)")
    mode.add_argument("--loop", action="store_true", help="run now, then on the in-season/offseason schedule")
    parser.add_argument("--data-dir", help="data directory (default $NFL_DATA_DIR or ./data)")
    mode.add_argument("--check", action="store_true", help="health check: exit 0 if a pass finished in the last 8 days")
    parser.add_argument("--force", action="store_true", help="ignore caches and re-download, including frozen seasons")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines print signed redirect URLs
    root = store.data_dir(args.data_dir)
    if args.check:
        last = store.read_state(root).get("last_checked")
        if not last:
            return 1
        age = utcnow() - dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
        return 0 if age < dt.timedelta(days=8) else 1
    if not args.loop:
        return 0 if run_once(root, args.force) else 1
    while True:
        try:
            run_once(root, args.force)
        except Exception:  # never let the scheduler die
            log.exception("refresh pass crashed")
        wake = next_run(utcnow())
        log.info("next refresh at %s", iso(wake))
        while (remaining := (wake - utcnow()).total_seconds()) > 0:
            time.sleep(min(remaining, 3600))


if __name__ == "__main__":
    sys.exit(main())
