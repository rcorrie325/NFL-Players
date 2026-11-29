import { useState } from "react";
import { api, Meta, PlayerSummary, Scoring } from "../api";
import { useAsync } from "../hooks";
import { fmt } from "../series";

export function LeaderboardView({ meta, season, scoring, selectedIds, canAdd, onAdd }: {
  meta: Meta; season: number; scoring: Scoring; selectedIds: string[]; canAdd: boolean; onAdd: (p: PlayerSummary) => void;
}) {
  const [position, setPosition] = useState("");
  const [sort, setSort] = useState("points");
  const [minGames, setMinGames] = useState(1);
  const res = useAsync((signal) => api.leaderboard(season, position, sort, minGames, scoring, signal), [season, position, sort, minGames, JSON.stringify(scoring)]);
  return (
    <section className="section" aria-labelledby="lb-h">
      <h2 id="lb-h">
        <span className="idx">01</span>Leaderboard
      </h2>
      <p className="sub">Top 50 for the {season} regular season under your scoring settings.</p>
      <div className="controls" style={{ paddingTop: 0 }}>
        <div className="field">
          <label htmlFor="lb-pos">Position</label>
          <select id="lb-pos" value={position} onChange={(e) => setPosition(e.target.value)}>
            <option value="">All (QB/RB/WR/TE)</option>
            {meta.positions.map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="lb-sort">Rank by</label>
          <select id="lb-sort" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="points">Total points</option>
            <option value="ppg">Points per game</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="lb-min">Min. games</label>
          <input id="lb-min" type="number" min={1} max={17} value={minGames}
            onChange={(e) => setMinGames(Math.min(17, Math.max(1, Number(e.target.value) || 1)))} />
        </div>
      </div>
      {res.error && <p className="error" role="alert">{res.error}</p>}
      {res.data && (
        <div className="table-wrap">
          <table className="box">
            <caption>{res.loading ? "Updating…" : `${res.data.results.length} players`}</caption>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col" className="left">Player</th>
                <th scope="col">Pos</th>
                <th scope="col" className="hide-sm">Team</th>
                <th scope="col">G</th>
                <th scope="col">Points</th>
                <th scope="col">Pts/G</th>
                <th scope="col"><span className="sr-only">Action</span></th>
              </tr>
            </thead>
            <tbody>
              {res.data.results.map((r) => (
                <tr key={r.player_id}>
                  <td>{r.rank}</td>
                  <th scope="row">{r.name}</th>
                  <td>{r.position}</td>
                  <td className="hide-sm">{r.team ?? "FA"}</td>
                  <td>{r.games}</td>
                  <td>{fmt(r.points)}</td>
                  <td>{fmt(r.ppg)}</td>
                  <td>
                    <button className="btn small" disabled={!canAdd || selectedIds.includes(r.player_id)} onClick={() => onAdd(r)}
                      aria-label={`Add ${r.name} to the comparison`}>
                      {selectedIds.includes(r.player_id) ? "Added" : "+ Add"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
