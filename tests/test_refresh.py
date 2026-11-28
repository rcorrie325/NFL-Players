import datetime as dt
import io
import os

import httpx
import pandas as pd
import pytest

from nfl_players import PlayerData, store
from nfl_players.refresh import Refresher, in_season, next_run
from conftest import REG_2025, WEEK_2025

API = "https://api.example/release"
DL = "https://dl.example"


def parquet_bytes(df):
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return buf.getvalue()


class FakeUpstream:
    """Serves the stats_player release for 2025 (past) and 2026 (current, built from 2025 data)."""

    def __init__(self):
        reg = pd.read_parquet(REG_2025)
        week = pd.read_parquet(WEEK_2025)
        self.files = {}
        for season in (2025, 2026):
            self.files[f"stats_player_reg_{season}.parquet"] = parquet_bytes(reg.assign(season=season))
            self.files[f"stats_player_week_{season}.parquet"] = parquet_bytes(week.assign(season=season))
        self.updated = {name: "2026-11-01T10:00:00Z" for name in self.files}
        self.requests = []
        self.down = False
        self.api_down = False

    def handler(self, request: httpx.Request):
        self.requests.append((request.method, str(request.url), dict(request.headers)))
        if self.down:
            raise httpx.ConnectError("network down", request=request)
        url = str(request.url)
        if url == API:
            if self.api_down:
                return httpx.Response(503)
            etag = '"' + "|".join(sorted(self.updated.values())) + str(hash(tuple(sorted(self.updated.items())))) + '"'
            if request.headers.get("if-none-match") == etag:
                return httpx.Response(304)
            assets = [{"name": n, "updated_at": self.updated[n], "size": len(b), "browser_download_url": f"{DL}/{n}"}
                      for n, b in self.files.items()]
            return httpx.Response(200, json={"assets": assets}, headers={"etag": etag})
        name = url.rsplit("/", 1)[-1]
        if name in self.files:
            etag = f'"{name}-{self.updated[name]}"'
            if request.headers.get("if-none-match") == etag:
                return httpx.Response(304)
            return httpx.Response(200, content=self.files[name], headers={"etag": etag})
        return httpx.Response(404)

    def bump(self, name, data=None):
        self.updated[name] = "2026-11-02T10:00:00Z"
        if data is not None:
            self.files[name] = data


@pytest.fixture
def upstream():
    return FakeUpstream()


def run(root, upstream, **kw):
    client = httpx.Client(transport=httpx.MockTransport(upstream.handler), follow_redirects=True)
    return Refresher(root, [2025, 2026], 2026, client=client, release_api=API, download_base=DL, **kw).run()


def downloads(upstream):
    return [u for m, u, _ in upstream.requests if u.startswith(DL)]


def test_bootstrap_then_idempotent(tmp_path, upstream):
    assert run(tmp_path, upstream)
    for season in (2025, 2026):
        assert store.current_dir(tmp_path, season).is_symlink()
        assert store.find_season_file(tmp_path, "reg", season)
    state = store.read_state(tmp_path)
    assert state["data_as_of"] == "2026-11-01T10:00:00Z" and state["last_run_ok"]
    assert len(downloads(upstream)) == 4
    pdata = PlayerData(data_dir=tmp_path, seasons=[2025, 2026], season=2026)
    assert pdata.seasons == [2025, 2026]

    upstream.requests.clear()
    version = os.readlink(store.current_dir(tmp_path, 2026))
    assert run(tmp_path, upstream)
    assert downloads(upstream) == []  # nothing changed -> no downloads
    assert any(h.get("if-none-match") for _, u, h in upstream.requests if u == API)  # conditional GET
    assert os.readlink(store.current_dir(tmp_path, 2026)) == version


def test_only_current_season_refreshes(tmp_path, upstream):
    run(tmp_path, upstream)
    upstream.requests.clear()
    upstream.bump("stats_player_reg_2025.parquet")  # past season: frozen
    upstream.bump("stats_player_week_2026.parquet")
    assert run(tmp_path, upstream)
    assert downloads(upstream) == [f"{DL}/stats_player_week_2026.parquet"]
    state = store.read_state(tmp_path)
    assert state["seasons"]["2025"]["last_outcome"] == "frozen"
    assert state["seasons"]["2026"]["last_outcome"] == "updated"
    assert state["data_as_of"] == "2026-11-02T10:00:00Z"
    versions = list((store.season_dir(tmp_path, 2026) / "versions").iterdir())
    assert len(versions) == 2


@pytest.mark.parametrize("bad", ["garbage", "missing_cols", "shrink", "wrong_season"])
def test_bad_download_keeps_last_good(tmp_path, upstream, bad):
    run(tmp_path, upstream)
    good = os.readlink(store.current_dir(tmp_path, 2026))
    reg = pd.read_parquet(REG_2025).assign(season=2026)
    data = {
        "garbage": b"<html>rate limited</html>",
        "missing_cols": parquet_bytes(reg.drop(columns=["receiving_yards"])),
        "shrink": parquet_bytes(reg.head(int(len(reg) * 0.9))),
        "wrong_season": parquet_bytes(reg.assign(season=2025)),
    }[bad]
    upstream.bump("stats_player_reg_2026.parquet", data)
    assert run(tmp_path, upstream) is False
    assert os.readlink(store.current_dir(tmp_path, 2026)) == good
    state = store.read_state(tmp_path)
    assert state["seasons"]["2026"]["last_outcome"] == "failed"
    assert "last_error" in state["seasons"]["2026"]
    assert not list((store.season_dir(tmp_path, 2026) / "versions").glob(".staging-*"))
    PlayerData(data_dir=tmp_path, seasons=[2026], season=2026)  # still loadable


def test_network_down_keeps_last_good(tmp_path, upstream):
    run(tmp_path, upstream)
    good = os.readlink(store.current_dir(tmp_path, 2026))
    upstream.down = True
    assert run(tmp_path, upstream) is False
    assert os.readlink(store.current_dir(tmp_path, 2026)) == good
    assert store.read_state(tmp_path)["seasons"]["2025"]["last_outcome"] == "frozen"


def test_api_down_falls_back_to_conditional_download(tmp_path, upstream):
    run(tmp_path, upstream)
    upstream.api_down = True
    upstream.requests.clear()
    assert run(tmp_path, upstream)
    hits = [(u, h) for _, u, h in upstream.requests if u.startswith(DL)]
    assert hits and all(h.get("if-none-match") for _, h in hits)
    assert store.read_state(tmp_path)["seasons"]["2026"]["last_outcome"] == "unchanged"


def test_schedule():
    utc = dt.timezone.utc
    assert in_season(dt.date(2026, 11, 28)) and in_season(dt.date(2027, 2, 15))
    assert not in_season(dt.date(2027, 2, 16)) and not in_season(dt.date(2027, 6, 1))
    assert next_run(dt.datetime(2026, 11, 28, 9, 0, tzinfo=utc)) == dt.datetime(2026, 11, 28, 10, 0, tzinfo=utc)
    assert next_run(dt.datetime(2026, 11, 28, 11, 0, tzinfo=utc)) == dt.datetime(2026, 11, 29, 10, 0, tzinfo=utc)
    nxt = next_run(dt.datetime(2027, 6, 3, 12, 0, tzinfo=utc))  # a Thursday in June -> next Tuesday
    assert nxt.weekday() == 1 and nxt == dt.datetime(2027, 6, 8, 10, 0, tzinfo=utc)


def test_current_season_rule():
    assert store.current_season(dt.date(2026, 11, 28)) == 2026
    assert store.current_season(dt.date(2027, 1, 20)) == 2026
    assert store.current_season(dt.date(2027, 9, 1)) == 2027
