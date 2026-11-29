export type Preset = "ppr" | "half" | "standard";
export type PositionGroup = "QB" | "RB" | "WR" | "TE";

export interface Scoring {
  preset: Preset;
  overrides: Record<string, number>;
}

export interface SeasonMeta {
  season: number;
  data_as_of: string | null;
  max_week: number;
  frozen: boolean;
  players: number;
}

export interface Meta {
  current_season: number;
  seasons: SeasonMeta[];
  data_as_of: string | null;
  last_checked: string | null;
  last_run_ok: boolean | null;
  attribution: { text: string; source_url: string; license_url: string };
  positions: PositionGroup[];
  scoring: {
    default: Record<string, number>;
    presets: Record<Preset, Record<string, number>>;
    labels: Record<string, string>;
    order: string[];
  };
  limits: { compare_max: number; team_max: number };
  bench_rule: { factor: number; min: number };
  home_url?: string | null;
  version: string;
}

export interface PlayerSummary {
  player_id: string;
  name: string;
  short_name: string;
  position: string;
  position_group: PositionGroup;
  team: string | null;
  games: number;
  season: number;
  ppg_ppr?: number;
}

export interface WeekPoint {
  week: number;
  points: number | null;
  opponent: string | null;
}

export interface Consistency {
  weeks: number;
  mean: number;
  std_dev: number;
  floor: number;
  ceiling: number;
  best: number;
  boom_weeks: number;
  bust_weeks: number;
  boom_threshold: number;
  bust_threshold: number;
}

export interface Radar {
  position_group: string;
  pool_size: number;
  percentiles: Record<string, number | null>;
  values: Record<string, number>;
}

export interface ComparePlayer extends PlayerSummary {
  totals: Record<string, number>;
  per_game: Record<string, number>;
  weekly: WeekPoint[];
  consistency: Consistency;
  radar: Radar | null;
}

export interface CompareRow {
  key: string;
  basis: "totals" | "per_game";
  label: string;
  values: (number | null)[];
  better: "high" | "low";
}

export interface CompareResponse {
  season: number;
  scoring: Record<string, number>;
  max_week: number;
  players: ComparePlayer[];
  rows: CompareRow[];
  summary: string;
  radar_axes: string[];
}

export interface SimilarResult {
  player_id: string;
  name: string;
  position: string;
  position_group: string;
  team: string | null;
  games: number;
  similarity: number;
  ppg_ppr: number;
}

export interface TeamSideResult {
  total: number;
  players: { player_id: string; name: string; position: string; points_per_game: number; starter: boolean; counted: number }[];
}

export interface TeamCompareResponse {
  season: number;
  bench_rule: boolean;
  team1: TeamSideResult;
  team2: TeamSideResult;
  difference: number;
  message: string;
}

export interface LeaderRow extends PlayerSummary {
  rank: number;
  points: number;
  ppg: number;
  nflverse_ppr: number;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit & { signal?: AbortSignal }): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

function scoringParams(scoring: Scoring): Record<string, string> {
  const out: Record<string, string> = { preset: scoring.preset };
  for (const [k, v] of Object.entries(scoring.overrides)) out[k] = String(v);
  return out;
}

const qs = (params: Record<string, string | number | undefined | null>) => {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  return u.toString();
};

export const api = {
  meta: () => request<Meta>("/api/meta"),
  search: (q: string, season: number, position: string, signal?: AbortSignal) =>
    request<{ results: PlayerSummary[] }>(`/api/players?${qs({ q, season, position, limit: 12 })}`, { signal }),
  compare: (season: number, player_ids: string[], scoring: Scoring, signal?: AbortSignal) =>
    request<CompareResponse>("/api/compare", {
      method: "POST",
      body: JSON.stringify({ season, player_ids, scoring }),
      signal,
    }),
  similar: (id: string, season: number, metric: string, signal?: AbortSignal) =>
    request<{ results: SimilarResult[]; features: string[] }>(`/api/similar/${encodeURIComponent(id)}?${qs({ season, metric, k: 6 })}`, { signal }),
  team: (
    season: number,
    team1: { player_ids: string[]; starters: string[] },
    team2: { player_ids: string[]; starters: string[] },
    bench_rule: boolean,
    scoring: Scoring,
    signal?: AbortSignal,
  ) =>
    request<TeamCompareResponse>("/api/team-compare", {
      method: "POST",
      body: JSON.stringify({ season, team1, team2, bench_rule, scoring }),
      signal,
    }),
  leaderboard: (season: number, position: string, sort: string, minGames: number, scoring: Scoring, signal?: AbortSignal) =>
    request<{ results: LeaderRow[] }>(
      `/api/leaderboard?${qs({ season, position, sort, min_games: minGames, limit: 50, ...scoringParams(scoring) })}`,
      { signal },
    ),
};
