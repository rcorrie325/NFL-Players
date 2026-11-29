import type { Meta, Scoring } from "./api";

/** League scoring state. Overrides are always relative to full PPR, so the same
 *  object round-trips through the API, the URL and localStorage. */
export type ScoringMode = "default" | "ppr" | "half" | "standard" | "custom";
export interface ScoringState {
  mode: ScoringMode;
  overrides: Record<string, number>;
}

export const MODES: { id: ScoringMode; label: string }[] = [
  { id: "default", label: "Default (PPR)" },
  { id: "ppr", label: "PPR" },
  { id: "half", label: "Half-PPR" },
  { id: "standard", label: "Standard" },
  { id: "custom", label: "Custom (my league)" },
];

export const SCORE_MIN = -10;
export const SCORE_MAX = 10;
export const DEFAULT_STATE: ScoringState = { mode: "default", overrides: {} };

export interface FieldDef {
  key: string;
  group: "Passing" | "Rushing" | "Receiving" | "Other";
  label: string;
  unit: string;
  step: number;
  perYards?: boolean;
}

/** Every key the backend supports (nfl_players/scoring.py DEFAULT_SCORING). */
export const FIELDS: FieldDef[] = [
  { key: "passing_yards_score", group: "Passing", label: "Points per passing yard", unit: "pts/yd", step: 0.01, perYards: true },
  { key: "td_score_passing", group: "Passing", label: "Passing TD", unit: "pts", step: 0.5 },
  { key: "interception_score", group: "Passing", label: "Interception thrown", unit: "pts", step: 0.5 },
  { key: "sack_score", group: "Passing", label: "Sack taken", unit: "pts", step: 0.5 },
  { key: "rushing_yards_score", group: "Rushing", label: "Points per rushing yard", unit: "pts/yd", step: 0.01, perYards: true },
  { key: "td_rushing", group: "Rushing", label: "Rushing TD", unit: "pts", step: 0.5 },
  { key: "receptions_score", group: "Receiving", label: "Points per reception", unit: "pts", step: 0.25 },
  { key: "receiving_yards_score", group: "Receiving", label: "Points per receiving yard", unit: "pts/yd", step: 0.01, perYards: true },
  { key: "td_receiving", group: "Receiving", label: "Receiving TD", unit: "pts", step: 0.5 },
  { key: "fumble_score", group: "Other", label: "Fumble lost", unit: "pts", step: 0.5 },
  { key: "conversion_score", group: "Other", label: "2-pt conversion", unit: "pts", step: 0.5 },
  { key: "td_special_teams", group: "Other", label: "Special teams TD", unit: "pts", step: 0.5 },
];

export function validateValue(v: number): string | null {
  if (!Number.isFinite(v)) return "Enter a number.";
  if (v < SCORE_MIN || v > SCORE_MAX) return `Must be between ${SCORE_MIN} and ${SCORE_MAX}.`;
  return null;
}

export function baseFor(meta: Meta, mode: ScoringMode): Record<string, number> {
  const p = meta.scoring.presets;
  return mode === "half" ? p.half : mode === "standard" ? p.standard : p.ppr;
}

/** All 12 effective values for the current state. */
export function effectiveValues(meta: Meta, s: ScoringState): Record<string, number> {
  return { ...baseFor(meta, s.mode), ...(s.mode === "custom" ? s.overrides : {}) };
}

/** Put a full values dict into custom state (stores only differences from PPR). */
export function customFrom(meta: Meta, values: Record<string, number>): ScoringState {
  const ppr = meta.scoring.presets.ppr;
  const overrides: Record<string, number> = {};
  for (const f of FIELDS) if (values[f.key] !== ppr[f.key]) overrides[f.key] = values[f.key];
  return { mode: "custom", overrides };
}

/** What the API wants: a preset plus overrides. */
export function toApiScoring(s: ScoringState): Scoring {
  if (s.mode === "half" || s.mode === "standard") return { preset: s.mode, overrides: {} };
  return { preset: "ppr", overrides: s.mode === "custom" ? s.overrides : {} };
}

const KEYS = new Set(FIELDS.map((f) => f.key));

function cleanOverrides(o: unknown): Record<string, number> | null {
  if (!o || typeof o !== "object") return null;
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(o as Record<string, unknown>)) {
    if (!KEYS.has(k) || typeof v !== "number" || validateValue(v)) return null;
    out[k] = v;
  }
  return out;
}

const isMode = (m: unknown): m is ScoringMode => MODES.some((x) => x.id === m);

export function scoringToParams(s: ScoringState, u: URLSearchParams) {
  u.set("scoring", s.mode);
  if (s.mode === "custom") {
    const parts = Object.entries(s.overrides).map(([k, v]) => `${k}:${v}`);
    if (parts.length) u.set("sc", parts.join(","));
  }
}

/** Returns null when the URL carries no (valid) scoring setting. */
export function scoringFromParams(u: URLSearchParams): ScoringState | null {
  const mode = u.get("scoring");
  if (!isMode(mode)) return null;
  if (mode !== "custom") return { mode, overrides: {} };
  const overrides: Record<string, number> = {};
  for (const part of (u.get("sc") ?? "").split(",")) {
    if (!part) continue;
    const [k, raw] = part.split(":");
    const v = Number(raw);
    if (!KEYS.has(k) || raw === "" || raw === undefined || validateValue(v)) continue;
    overrides[k] = v;
  }
  return { mode, overrides };
}

const STORE_KEY = "nfl-scoring";

export function loadStoredScoring(): ScoringState | null {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    const overrides = cleanOverrides(p?.overrides ?? {});
    if (!isMode(p?.mode) || !overrides) return null;
    return { mode: p.mode, overrides: p.mode === "custom" ? overrides : {} };
  } catch {
    return null;
  }
}

export function storeScoring(s: ScoringState) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(s));
  } catch {
    /* storage blocked: the app still works, settings just do not persist */
  }
}
