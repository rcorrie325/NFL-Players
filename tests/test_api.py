import pytest
from fastapi.testclient import TestClient

from nfl_players.api import app as app_module


@pytest.fixture
def client(flat_data_dir, monkeypatch):
    monkeypatch.setattr(app_module, "ROOT", flat_data_dir)
    monkeypatch.setattr(app_module, "hub", app_module.DataHub(flat_data_dir, check_every=0))
    return TestClient(app_module.app)


CHASE = "00-0036900"  # Ja'Marr Chase
NACUA = "00-0039075"  # Puka Nacua


def ids(client, name):
    return client.get("/api/players", params={"q": name}).json()["results"][0]["player_id"]


def test_health_and_meta(client):
    assert client.get("/api/health").json()["status"] == "ok"
    meta = client.get("/api/meta").json()
    assert meta["current_season"] == 2025
    assert meta["attribution"]["text"] == "Data: nflverse (CC-BY-4.0)"
    assert set(meta["scoring"]["presets"]) == {"ppr", "half", "standard"}
    assert meta["home_url"] == "https://ravicorrie.com/projects/nfl"


def test_home_url_env(client, monkeypatch):
    monkeypatch.setenv("NFL_HOME_URL", "https://example.org/x")
    assert client.get("/api/meta").json()["home_url"] == "https://example.org/x"
    monkeypatch.setenv("NFL_HOME_URL", "javascript:alert(1)")
    assert client.get("/api/meta").json()["home_url"] == "https://ravicorrie.com/projects/nfl"


def test_search(client):
    res = client.get("/api/players", params={"q": "chase", "position": "WR"}).json()["results"]
    assert res and res[0]["name"] == "Ja'Marr Chase" and all(r["position_group"] == "WR" for r in res)
    assert client.get("/api/players", params={"q": "x" * 61}).status_code == 422
    assert client.get("/api/players", params={"season": 1990}).status_code == 422
    assert client.get("/api/players", params={"season": 2020}).status_code == 404


def test_player_detail_weekly(client):
    pid = ids(client, "Ja'Marr Chase")
    body = client.get(f"/api/players/{pid}").json()
    assert len(body["weekly"]) == 18
    played = [w["points"] for w in body["weekly"] if w["points"] is not None]
    assert sum(played) == pytest.approx(body["totals"]["points"], abs=0.05)
    std = client.get(f"/api/players/{pid}", params={"preset": "standard"}).json()
    assert std["totals"]["points"] < body["totals"]["points"]
    assert client.get("/api/players/'; DROP TABLE x").status_code in (404, 422)


def test_compare_presets_change_values(client):
    a, b, c = ids(client, "Ja'Marr Chase"), ids(client, "Puka Nacua"), ids(client, "Bijan Robinson")
    ppr = client.post("/api/compare", json={"player_ids": [a, b, c]}).json()
    half = client.post("/api/compare", json={"player_ids": [a, b, c], "scoring": {"preset": "half"}}).json()
    custom = client.post("/api/compare", json={"player_ids": [a, b, c],
                                                "scoring": {"preset": "ppr", "overrides": {"td_receiving": 10}}}).json()
    p = [x["totals"]["points"] for x in ppr["players"]]
    h = [x["totals"]["points"] for x in half["players"]]
    cu = [x["totals"]["points"] for x in custom["players"]]
    assert all(x > y for x, y in zip(p, h)) and all(x >= y for x, y in zip(cu, p))
    assert ppr["players"][0]["radar"]["percentiles"]["Points/G"] > 90
    assert {r["key"] for r in ppr["rows"]} >= {"points", "ppg", "receiving_yards"}
    assert ppr["summary"]


@pytest.mark.parametrize("payload", [
    {"player_ids": ["00-0036900"]},
    {"player_ids": ["00-0036900"] * 2},
    {"player_ids": [f"00-00{i}" for i in range(5)]},
    {"player_ids": ["00-0036900", "00-0039075"], "scoring": {"overrides": {"bogus": 1}}},
    {"player_ids": ["00-0036900", "00-0039075"], "scoring": {"overrides": {"td_rushing": 1e9}}},
    {"player_ids": ["00-0036900", "bad id!"]},
])
def test_compare_validation(client, payload):
    assert client.post("/api/compare", json=payload).status_code == 422


def test_compare_unknown_player_is_404(client):
    assert client.post("/api/compare", json={"player_ids": ["00-0036900", "00-9999999"]}).status_code == 404


def test_team_compare(client):
    a, b, c = ids(client, "Ja'Marr Chase"), ids(client, "Puka Nacua"), ids(client, "Bijan Robinson")
    plain = client.post("/api/team-compare", json={"team1": {"player_ids": [a, b]}, "team2": {"player_ids": [c]}}).json()
    assert plain["difference"] == pytest.approx(plain["team1"]["total"] - plain["team2"]["total"], abs=0.02)
    benched = client.post("/api/team-compare", json={"team1": {"player_ids": [a, b], "starters": [a]},
                                                      "team2": {"player_ids": [c], "starters": [c]}, "bench_rule": True}).json()
    assert benched["team1"]["total"] < plain["team1"]["total"]
    assert benched["message"].startswith("Group")


def test_similar_same_position(client):
    pid = ids(client, "Ja'Marr Chase")
    for metric in ("cosine", "euclidean"):
        res = client.get(f"/api/similar/{pid}", params={"metric": metric, "k": 5}).json()["results"]
        assert len(res) == 5 and all(r["position_group"] == "WR" for r in res) and pid not in {r["player_id"] for r in res}


def test_leaderboard(client):
    res = client.get("/api/leaderboard", params={"position": "QB", "limit": 10}).json()["results"]
    assert len(res) == 10 and [r["rank"] for r in res] == list(range(1, 11))
    assert all(r["position_group"] == "QB" for r in res)
    assert res[0]["points"] >= res[-1]["points"]
    for r in res:
        assert r["points"] == pytest.approx(r["nflverse_ppr"], abs=0.01)
    std = client.get("/api/leaderboard", params={"preset": "standard", "receptions_score": 0.25, "limit": 5}).json()
    assert std["scoring"]["receptions_score"] == 0.25
    assert client.get("/api/leaderboard", params={"limit": 500}).status_code == 422


def test_no_data_gives_503(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "ROOT", tmp_path)
    monkeypatch.setattr(app_module, "hub", app_module.DataHub(tmp_path, check_every=0))
    c = TestClient(app_module.app)
    assert c.get("/api/health").status_code == 503
    assert c.get("/api/meta").status_code == 503


ALL_KEYS = ["passing_yards_score", "td_score_passing", "interception_score", "sack_score", "rushing_yards_score",
            "td_rushing", "receptions_score", "receiving_yards_score", "td_receiving", "fumble_score",
            "conversion_score", "td_special_teams"]


def test_meta_lists_every_scoring_key(client):
    meta = client.get("/api/meta").json()["scoring"]
    assert sorted(meta["order"]) == sorted(ALL_KEYS) == sorted(meta["default"])
    assert all(k in meta["labels"] for k in ALL_KEYS)


def test_every_key_accepted_in_post_and_get(client):
    a, b = "00-0036900", "00-0039075"
    overrides = {k: 0.5 for k in ALL_KEYS}
    r = client.post("/api/compare", json={"player_ids": [a, b], "scoring": {"overrides": overrides}})
    assert r.status_code == 200 and r.json()["scoring"] == overrides
    r = client.get("/api/leaderboard", params={**overrides, "limit": 3})
    assert r.status_code == 200 and r.json()["scoring"] == overrides
    r = client.post("/api/team-compare", json={"team1": {"player_ids": [a], "starters": [a]},
                                               "team2": {"player_ids": [b], "starters": [b]},
                                               "scoring": {"overrides": overrides}})
    assert r.status_code == 200 and r.json()["scoring"] == overrides


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "abc", "1000"])
def test_get_scoring_rejects_bad_values(client, bad):
    r = client.get("/api/leaderboard", params={"td_receiving": bad})
    assert r.status_code == 422


def test_post_scoring_rejects_unknown_key_and_message(client):
    r = client.post("/api/compare", json={"player_ids": ["00-0036900", "00-0039075"], "scoring": {"overrides": {"bogus": 1}}})
    assert r.status_code == 422 and "unknown scoring keys" in r.text
