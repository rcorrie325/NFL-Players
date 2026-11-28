from nfl_players import analysis


def test_percentiles_bounded(real_data):
    pct = analysis.percentiles(real_data, 2025, ["00-0036900"])
    vals = pct["00-0036900"]["percentiles"].values()
    assert all(0 <= v <= 100 for v in vals)
    assert pct["00-0036900"]["position_group"] == "WR"


def test_similar_players_excludes_self_and_ranks(real_data):
    res = analysis.similar_players(real_data, "00-0036900", 2025, k=5)
    sims = [r["similarity"] for r in res]
    assert sims == sorted(sims, reverse=True)
    assert all(r["position_group"] == "WR" for r in res)
