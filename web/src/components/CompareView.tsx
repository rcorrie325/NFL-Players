import { useState } from "react";
import { api, CompareResponse, Meta, PlayerSummary, Scoring } from "../api";
import { useAsync } from "../hooks";
import { fmt, Swatch } from "../series";
import { PlayerPicker } from "./PlayerPicker";
import { RadarChart } from "./RadarChart";
import { WeeklyChart } from "./WeeklyChart";

interface Props {
  meta: Meta;
  season: number;
  scoring: Scoring;
  selected: PlayerSummary[];
  setSelected: (p: PlayerSummary[]) => void;
}

function bestIndexes(values: (number | null)[], better: "high" | "low"): Set<number> {
  const nums = values.map((v) => (v === null || v === undefined ? null : v));
  const valid = nums.filter((v): v is number => v !== null);
  if (valid.length < 2) return new Set();
  const target = better === "high" ? Math.max(...valid) : Math.min(...valid);
  if (valid.every((v) => v === target)) return new Set();
  return new Set(nums.flatMap((v, i) => (v === target ? [i] : [])));
}

function CompareTable({ data }: { data: CompareResponse }) {
  const groups: { title: string; basis: "totals" | "per_game" }[] = [
    { title: "Season totals", basis: "totals" },
    { title: "Per game", basis: "per_game" },
  ];
  return (
    <div className="table-wrap">
      <table className="box">
        <caption>Best value in each row is highlighted (▲). Fewer interceptions and fumbles count as better.</caption>
        <thead>
          <tr>
            <th scope="col" className="left">
              Stat
            </th>
            {data.players.map((p, i) => (
              <th scope="col" key={p.player_id}>
                <span className="player-head">
                  <span className="nm">
                    <Swatch slot={i} size={12} />
                    <span className="full-name">{p.name}</span>
                    <span className="short-name" aria-hidden="true">{p.short_name}</span>
                  </span>
                  <small>
                    {p.position} · {p.team ?? "FA"}
                  </small>
                </span>
              </th>
            ))}
          </tr>
        </thead>
        {groups.map((g) => (
          <tbody key={g.basis}>
            <tr className="group-row">
              <th colSpan={data.players.length + 1} scope="colgroup">
                {g.title}
              </th>
            </tr>
            {data.rows
              .filter((r) => r.basis === g.basis)
              .map((r) => {
                const best = bestIndexes(r.values, r.better);
                const digits = r.key === "ppg" || r.key === "points" || g.basis === "per_game" ? 1 : 0;
                return (
                  <tr key={`${r.basis}-${r.key}`}>
                    <th scope="row">{r.label}</th>
                    {r.values.map((v, i) => (
                      <td key={i} className={best.has(i) ? "best" : undefined}>
                        {fmt(v, r.key === "points" ? 1 : digits)}
                        {best.has(i) && <span className="sr-only"> (best)</span>}
                      </td>
                    ))}
                  </tr>
                );
              })}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function ConsistencyTiles({ data }: { data: CompareResponse }) {
  return (
    <div className="tiles">
      {data.players.map((p, i) => {
        const c = p.consistency;
        return (
          <section className="tile" key={p.player_id} style={{ ["--tile-color" as string]: `var(--series-${i + 1})` }} aria-label={`${p.name} consistency`}>
            <h3>
              <Swatch slot={i} size={12} /> {p.name}
            </h3>
            <dl>
              <div>
                <dt>Avg</dt>
                <dd>{fmt(c.mean)}</dd>
              </div>
              <div>
                <dt>Std dev</dt>
                <dd>{fmt(c.std_dev)}</dd>
              </div>
              <div>
                <dt>Best</dt>
                <dd>{fmt(c.best)}</dd>
              </div>
              <div>
                <dt>Floor (p25)</dt>
                <dd>{fmt(c.floor)}</dd>
              </div>
              <div>
                <dt>Boom ≥{c.boom_threshold}</dt>
                <dd>
                  {c.boom_weeks}/{c.weeks}
                </dd>
              </div>
              <div>
                <dt>Bust &lt;{c.bust_threshold}</dt>
                <dd>
                  {c.bust_weeks}/{c.weeks}
                </dd>
              </div>
            </dl>
          </section>
        );
      })}
    </div>
  );
}

function SimilarPanel({ data, season, canAdd, onAdd }: { data: CompareResponse; season: number; canAdd: boolean; onAdd: (p: PlayerSummary) => void }) {
  const [focusId, setFocusId] = useState(data.players[0]?.player_id);
  const [metric, setMetric] = useState("cosine");
  const focus = data.players.find((p) => p.player_id === focusId) ?? data.players[0];
  const res = useAsync((signal) => (focus ? api.similar(focus.player_id, season, metric, signal) : null), [focus?.player_id, season, metric]);
  const taken = new Set(data.players.map((p) => p.player_id));
  return (
    <div>
      <div className="controls" style={{ borderBottom: 0, paddingTop: 0, marginBottom: 6 }}>
        <div className="field">
          <label htmlFor="sim-player">Players like</label>
          <select id="sim-player" value={focus?.player_id} onChange={(e) => setFocusId(e.target.value)}>
            {data.players.map((p) => (
              <option key={p.player_id} value={p.player_id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="sim-metric">Distance</label>
          <select id="sim-metric" value={metric} onChange={(e) => setMetric(e.target.value)}>
            <option value="cosine">Cosine (profile shape)</option>
            <option value="euclidean">Euclidean (shape + volume)</option>
          </select>
        </div>
      </div>
      {res.error && <p className="error">{res.error}</p>}
      {res.data && (
        <div className="table-wrap">
          <table className="box" aria-live="polite">
            <caption>
              Same position group, z-scored per-game stats ({res.data.features.join(", ").replace(/_/g, " ")}).
            </caption>
            <thead>
              <tr>
                <th scope="col" className="left">
                  Player
                </th>
                <th scope="col">Pos</th>
                <th scope="col" className="hide-sm">Team</th>
                <th scope="col">G</th>
                <th scope="col">PPR/G</th>
                <th scope="col">Similarity</th>
                <th scope="col">
                  <span className="sr-only">Action</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {res.data.results.map((r) => (
                <tr key={r.player_id}>
                  <th scope="row">{r.name}</th>
                  <td>{r.position}</td>
                  <td className="hide-sm">{r.team ?? "FA"}</td>
                  <td>{r.games}</td>
                  <td>{fmt(r.ppg_ppr)}</td>
                  <td>{fmt(r.similarity, 3)}</td>
                  <td>
                    <button
                      className="btn small"
                      disabled={!canAdd || taken.has(r.player_id)}
                      onClick={() =>
                        onAdd({ player_id: r.player_id, name: r.name, short_name: r.name, position: r.position, position_group: r.position_group as PlayerSummary["position_group"], team: r.team, games: r.games, season })
                      }
                      aria-label={`Add ${r.name} to the comparison`}
                    >
                      + Add
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function CompareView({ meta, season, scoring, selected, setSelected }: Props) {
  const max = meta.limits.compare_max;
  const ids = selected.map((p) => p.player_id);
  const res = useAsync((signal) => (ids.length >= 2 ? api.compare(season, ids, scoring, signal) : null), [ids.join(","), season, JSON.stringify(scoring)]);
  const add = (p: PlayerSummary) => selected.length < max && !ids.includes(p.player_id) && setSelected([...selected, p]);
  const errorText = res.error?.replace(/Player (\S+) not found/g, (_m, id) => `${selected.find((p) => p.player_id === id)?.name ?? id} has no stats`);

  return (
    <>
      <section className="section" aria-labelledby="pick-h">
        <h2 id="pick-h">
          <span className="idx">01</span>Pick players
        </h2>
        <p className="sub">
          Choose 2 to {max} players from the {season} season.
        </p>
        <PlayerPicker
          season={season}
          positions={meta.positions}
          selectedIds={ids}
          disabled={selected.length >= max}
          label={selected.length >= max ? `Limit of ${max} reached` : "Add a player"}
          onPick={add}
        />
        {selected.length > 0 && (
          <ul className="chips" aria-label="Selected players">
            {selected.map((p, i) => (
              <li className="chip" key={p.player_id}>
                <Swatch slot={i} />
                <span>{p.name}</span>
                <span className="pos">{p.position}</span>
                <button aria-label={`Remove ${p.name}`} onClick={() => setSelected(selected.filter((s) => s.player_id !== p.player_id))}>
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        {selected.length < 2 && <p className="hint">Add {2 - selected.length} more to compare. Try the Leaderboard tab for ideas.</p>}
        {errorText && <p className="error" role="alert">{errorText}</p>}
      </section>

      {res.data && !res.error && res.data.players.length >= 2 && (
        <>
          <section className="section" aria-labelledby="table-h">
            <h2 id="table-h">
              <span className="idx">02</span>Side by side
            </h2>
            <p className="sub">{res.loading ? "Updating…" : `${season} regular season, your scoring settings.`}</p>
            <CompareTable data={res.data} />
            <p className="summary-line">{res.data.summary.split("\n")[0]}</p>
          </section>
          <section className="section" aria-labelledby="weekly-h">
            <h2 id="weekly-h">
              <span className="idx">03</span>Week by week
            </h2>
            <p className="sub">Fantasy points per game played. Gaps are weeks without stats (bye, injury, inactive).</p>
            <WeeklyChart players={res.data.players} maxWeek={res.data.max_week} />
            <ConsistencyTiles data={res.data} />
          </section>
          <div className="grid-2">
            <section className="section" aria-labelledby="radar-h">
              <h2 id="radar-h">
                <span className="idx">04</span>Percentiles
              </h2>
              <p className="sub">Where each player ranks among his own position group (100 = best).</p>
              <RadarChart players={res.data.players} axes={res.data.radar_axes} />
            </section>
            <section className="section" aria-labelledby="sim-h">
              <h2 id="sim-h">
                <span className="idx">05</span>Similar players
              </h2>
              <p className="sub">Nearest statistical profiles at the same position.</p>
              <SimilarPanel data={res.data} season={season} canAdd={selected.length < max} onAdd={add} />
            </section>
          </div>
        </>
      )}
      {!res.data && res.loading && <p className="empty">Loading comparison…</p>}
    </>
  );
}
