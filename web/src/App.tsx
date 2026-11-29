import { useEffect, useState } from "react";
import { api, Meta, PlayerSummary, Preset, Scoring } from "./api";
import { CompareView } from "./components/CompareView";
import { LeaderboardView } from "./components/LeaderboardView";
import { TeamView } from "./components/TeamView";
import { useAsync } from "./hooks";
import { fmtDate } from "./series";

type Tab = "compare" | "team" | "leaders";
const TABS: { id: Tab; label: string }[] = [
  { id: "compare", label: "Compare" },
  { id: "team", label: "Team vs team" },
  { id: "leaders", label: "Leaderboard" },
];
const PRESETS: { id: Preset; label: string }[] = [
  { id: "ppr", label: "PPR" },
  { id: "half", label: "Half" },
  { id: "standard", label: "Standard" },
];
const HOME_URL = import.meta.env.VITE_HOME_URL || "https://ravicorrie.com/projects/nfl";
const REPO_URL = "https://github.com/rcorrie325/NFL-Players";

function readUrl() {
  const u = new URLSearchParams(window.location.search);
  const tab = (["compare", "team", "leaders"] as Tab[]).find((t) => t === u.get("tab")) ?? "compare";
  const preset = (["ppr", "half", "standard"] as Preset[]).find((p) => p === u.get("scoring")) ?? "ppr";
  const season = Number(u.get("season")) || null;
  const ids = (u.get("p") ?? "").split(",").filter((s) => /^[A-Za-z0-9-]{1,24}$/.test(s)).slice(0, 4);
  return { tab, preset, season, ids };
}

function useTheme(): [string | null, () => void] {
  const [theme, setTheme] = useState<string | null>(() => {
    try {
      return localStorage.getItem("nfl-theme");
    } catch {
      return null;
    }
  });
  useEffect(() => {
    if (theme) document.documentElement.setAttribute("data-theme", theme);
    else document.documentElement.removeAttribute("data-theme");
  }, [theme]);
  const toggle = () => {
    const dark = theme ? theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    const next = dark ? "light" : "dark";
    setTheme(next);
    try {
      localStorage.setItem("nfl-theme", next);
    } catch {
      /* storage blocked */
    }
  };
  return [theme, toggle];
}

function ScoringEditor({ meta, scoring, setScoring }: { meta: Meta; scoring: Scoring; setScoring: (s: Scoring) => void }) {
  const base = meta.scoring.presets[scoring.preset];
  return (
    <fieldset className="custom-scoring">
      <legend className="label">Custom scoring (starts from {scoring.preset.toUpperCase()})</legend>
      <div className="custom-grid">
        {meta.scoring.order.map((key) => {
          const value = scoring.overrides[key] ?? base[key];
          return (
            <div className="field" key={key}>
              <label htmlFor={`sc-${key}`}>{meta.scoring.labels[key] ?? key}</label>
              <input
                id={`sc-${key}`}
                type="number"
                step={key.endsWith("yards_score") ? 0.01 : 0.5}
                min={-100}
                max={100}
                value={value}
                onChange={(e) => {
                  const v = e.target.value === "" ? NaN : Number(e.target.value);
                  const overrides = { ...scoring.overrides };
                  if (Number.isFinite(v) && v !== base[key] && Math.abs(v) <= 100) overrides[key] = v;
                  else delete overrides[key];
                  setScoring({ ...scoring, overrides });
                }}
              />
            </div>
          );
        })}
      </div>
      <p className="hint">
        <button className="link-btn" type="button" onClick={() => setScoring({ ...scoring, overrides: {} })}>
          Reset to {scoring.preset.toUpperCase()}
        </button>{" "}
        · Changes apply instantly to every view.
      </p>
    </fieldset>
  );
}

export default function App() {
  const [initial] = useState(readUrl);
  const [tab, setTab] = useState<Tab>(initial.tab);
  const [season, setSeason] = useState<number | null>(initial.season);
  const [scoring, setScoring] = useState<Scoring>({ preset: initial.preset, overrides: {} });
  const [showCustom, setShowCustom] = useState(false);
  const [selected, setSelected] = useState<PlayerSummary[]>([]);
  const [theme, toggleTheme] = useTheme();
  const metaRes = useAsync(() => api.meta(), []);
  const meta = metaRes.data;
  const activeSeason = season ?? meta?.current_season ?? null;

  // Restore players from the URL once the season is known.
  useEffect(() => {
    if (!meta || !activeSeason || !initial.ids.length) return;
    Promise.all(initial.ids.map((id) => fetch(`/api/players/${id}?season=${activeSeason}`).then((r) => (r.ok ? r.json() : null))))
      .then((rows) => setSelected(rows.filter(Boolean).map((r) => r.player)))
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [meta]);

  useEffect(() => {
    if (!activeSeason) return;
    const u = new URLSearchParams();
    u.set("tab", tab);
    u.set("season", String(activeSeason));
    if (scoring.preset !== "ppr") u.set("scoring", scoring.preset);
    if (selected.length) u.set("p", selected.map((p) => p.player_id).join(","));
    window.history.replaceState(null, "", `?${u.toString()}`);
  }, [tab, activeSeason, scoring.preset, selected]);

  const homeUrl = meta?.home_url || HOME_URL;
  const dark = theme ? theme === "dark" : typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const seasonMeta = meta?.seasons.find((s) => s.season === activeSeason);
  const canAdd = selected.length < (meta?.limits.compare_max ?? 4);
  const addToCompare = (p: PlayerSummary) => {
    if (!canAdd || selected.some((s) => s.player_id === p.player_id)) return;
    setSelected([...selected, p]);
  };
  const customCount = Object.keys(scoring.overrides).length;

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="board">
        <div className="board-inner">
          <div className="board-top">
            <a className="home-link" href={homeUrl}>
              ← Ravi Corrie
            </a>
            <button className="theme-btn" type="button" onClick={toggleTheme} aria-label={`Switch to ${dark ? "light" : "dark"} theme`}>
              {dark ? "Light" : "Dark"} theme
            </button>
          </div>
          <div className="wordmark">
            <h1>
              NFL Players <span>Compare</span>
            </h1>
            <p>Fantasy stats, side by side.</p>
          </div>
          <nav className="tabs" role="tablist" aria-label="Views">
            {TABS.map((t) => (
              <button key={t.id} role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls="main" onClick={() => setTab(t.id)}>
                {t.label}
                {t.id === "compare" && selected.length > 0 ? ` (${selected.length})` : ""}
              </button>
            ))}
          </nav>
        </div>
      </header>

      <main id="main" role="tabpanel" aria-labelledby={`tab-${tab}`} tabIndex={-1}>
        {metaRes.error && (
          <p className="empty" role="alert">
            Couldn't load data: {metaRes.error}. If this is a fresh install, the refresh job may still be downloading.
          </p>
        )}
        {meta && activeSeason && (
          <>
            <div className="controls">
              <div className="field">
                <label htmlFor="season">Season</label>
                <select id="season" value={activeSeason} onChange={(e) => setSeason(Number(e.target.value))}>
                  {meta.seasons.map((s) => (
                    <option key={s.season} value={s.season}>
                      {s.season}
                      {s.season === meta.current_season ? " (current)" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <span className="label" id="scoring-label">
                  Scoring
                </span>
                <div className="seg" role="group" aria-labelledby="scoring-label">
                  {PRESETS.map((p) => (
                    <button key={p.id} type="button" aria-pressed={scoring.preset === p.id} onClick={() => setScoring({ preset: p.id, overrides: scoring.overrides })}>
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>
              <button className="btn" type="button" aria-expanded={showCustom} aria-controls="custom-scoring" onClick={() => setShowCustom(!showCustom)}>
                Custom{customCount ? ` (${customCount})` : ""}
              </button>
              {seasonMeta && (
                <p className="hint num" style={{ margin: "0 0 8px" }}>
                  Through week {seasonMeta.max_week}
                  {seasonMeta.frozen ? " · final" : ""}
                </p>
              )}
            </div>
            {showCustom && (
              <div id="custom-scoring">
                <ScoringEditor meta={meta} scoring={scoring} setScoring={setScoring} />
              </div>
            )}
            {tab === "compare" && <CompareView meta={meta} season={activeSeason} scoring={scoring} selected={selected} setSelected={setSelected} />}
            {tab === "team" && <TeamView meta={meta} season={activeSeason} scoring={scoring} />}
            {tab === "leaders" && (
              <LeaderboardView
                meta={meta}
                season={activeSeason}
                scoring={scoring}
                selectedIds={selected.map((p) => p.player_id)}
                canAdd={canAdd}
                onAdd={addToCompare}
              />
            )}
          </>
        )}
        {!meta && !metaRes.error && <p className="empty">Loading…</p>}
      </main>

      <footer className="site">
        <span className="asof">Data as of {fmtDate(meta?.data_as_of)}</span>
        <span>
          <a href={meta?.attribution.source_url ?? "https://github.com/nflverse/nflverse-data"}>Data: nflverse</a> (
          <a href={meta?.attribution.license_url ?? "https://creativecommons.org/licenses/by/4.0/"}>CC-BY-4.0</a>) · Regular season only ·{" "}
          <a href={REPO_URL}>Source on GitHub</a>
        </span>
      </footer>
    </>
  );
}
