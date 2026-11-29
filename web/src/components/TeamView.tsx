import { useState } from "react";
import { api, Meta, PlayerSummary, Scoring, TeamSideResult } from "../api";
import { useAsync } from "../hooks";
import { fmt } from "../series";
import { PlayerPicker } from "./PlayerPicker";

interface Side {
  players: PlayerSummary[];
  starters: string[];
}

function SideEditor({ title, side, setSide, meta, season, benchRule, result, otherIds }: {
  title: string; side: Side; setSide: (s: Side) => void; meta: Meta; season: number; benchRule: boolean;
  result?: TeamSideResult; otherIds: string[];
}) {
  const full = side.players.length >= meta.limits.team_max;
  const counted = new Map(result?.players.map((p) => [p.player_id, p]) ?? []);
  return (
    <section className="section" aria-label={title}>
      <h2>{title}</h2>
      <p className="sub">Up to {meta.limits.team_max} players. {benchRule ? "Tick the starters; everyone else is bench." : ""}</p>
      <PlayerPicker
        season={season}
        positions={meta.positions}
        selectedIds={[...side.players.map((p) => p.player_id), ...otherIds]}
        disabled={full}
        label={full ? "Roster full" : `Add to ${title}`}
        onPick={(p) => setSide({ players: [...side.players, p], starters: [...side.starters, p.player_id] })}
      />
      {side.players.length === 0 ? (
        <p className="hint">No players yet.</p>
      ) : (
        <ul className="roster">
          {side.players.map((p) => {
            const r = counted.get(p.player_id);
            return (
              <li key={p.player_id}>
                <span>
                  <b>{p.name}</b> <span className="hint">{p.position} · {p.team ?? "FA"}</span>
                </span>
                <span className="num">
                  {r && (
                    <span title="Points per game counted toward the total">
                      {fmt(r.counted)}
                      {benchRule && !r.starter && r.counted !== r.points_per_game ? ` (of ${fmt(r.points_per_game)})` : ""}
                    </span>
                  )}{" "}
                  {benchRule && (
                    <label>
                      <input
                        type="checkbox"
                        checked={side.starters.includes(p.player_id)}
                        onChange={(e) =>
                          setSide({
                            ...side,
                            starters: e.target.checked ? [...side.starters, p.player_id] : side.starters.filter((s) => s !== p.player_id),
                          })
                        }
                      />
                      Starter
                    </label>
                  )}{" "}
                  <button className="btn small" aria-label={`Remove ${p.name}`}
                    onClick={() => setSide({ players: side.players.filter((x) => x.player_id !== p.player_id), starters: side.starters.filter((s) => s !== p.player_id) })}>
                    ×
                  </button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function TeamView({ meta, season, scoring }: { meta: Meta; season: number; scoring: Scoring }) {
  const [a, setA] = useState<Side>({ players: [], starters: [] });
  const [b, setB] = useState<Side>({ players: [], starters: [] });
  const [benchRule, setBenchRule] = useState(false);
  const key = JSON.stringify([a, b, benchRule, scoring, season]);
  const res = useAsync(
    (signal) =>
      a.players.length && b.players.length
        ? api.team(season, { player_ids: a.players.map((p) => p.player_id), starters: a.starters },
            { player_ids: b.players.map((p) => p.player_id), starters: b.starters }, benchRule, scoring, signal)
        : null,
    [key],
  );
  const d = res.data && !res.error && a.players.length && b.players.length ? res.data : null;
  return (
    <>
      <section className="section" aria-labelledby="team-h">
        <h2 id="team-h">
          <span className="idx">01</span>Trade &amp; lineup analyzer
        </h2>
        <p className="sub">
          Each side scores the sum of its players' average points per game ({season}, your scoring) — a rough "expected weekly points".
        </p>
        <label className="toggle">
          <input type="checkbox" checked={benchRule} onChange={(e) => setBenchRule(e.target.checked)} />
          Apply the bench rule
        </label>
        <p className="hint">
          Bench rule (from the original toolkit): a non-starter's per-game average is multiplied by {meta.bench_rule.factor}, and counts as 0 if that is
          under {meta.bench_rule.min}. So a bench player only adds value if he averages {meta.bench_rule.min / meta.bench_rule.factor}+ points.
        </p>
        {d && (
          <div className="scoreline" role="status" aria-live="polite">
            <div className={`side${d.difference > 0 ? " lead" : ""}`}>
              <span>Side A</span>
              <b>{fmt(d.team1.total)}</b>
            </div>
            <div className="vs">VS</div>
            <div className={`side${d.difference < 0 ? " lead" : ""}`}>
              <span>Side B</span>
              <b>{fmt(d.team2.total)}</b>
            </div>
          </div>
        )}
        {d && <p className="summary-line">{d.message.replace(/(Team|Group) 1/g, "Side A").replace(/(Team|Group) 2/g, "Side B")}</p>}
        {res.error && <p className="error" role="alert">{res.error}</p>}
      </section>
      <div className="team-cols">
        <SideEditor title="Side A" side={a} setSide={setA} meta={meta} season={season} benchRule={benchRule} result={d?.team1} otherIds={b.players.map((p) => p.player_id)} />
        <SideEditor title="Side B" side={b} setSide={setB} meta={meta} season={season} benchRule={benchRule} result={d?.team2} otherIds={a.players.map((p) => p.player_id)} />
      </div>
    </>
  );
}
