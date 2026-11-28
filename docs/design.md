# NFL Players: fixed toolkit + comparison app (design)

## Intent
The owner's repo rcorrie325/NFL-Players is a fantasy-football comparison toolkit (3 Python files: PlayerData, PlayerStats, PlayerVisualizer). It scrapes stats on every run and has serious bugs. The owner wants three things:
- the code fixed,
- the scraping replaced with stored data that stays up to date,
- a web front end that makes comparing players easy, hosted like Encore with a portfolio page and GitHub link.

All changes go into the NFL-Players repo and are pushed.

## Decisions (owner approved option A)
- **Data source:** nflverse-data GitHub releases, tag `stats_player` (`stats_player_reg_{season}` and `stats_player_week_{season}`, parquet). License is CC-BY-4.0: credit "Data: nflverse" in the UI and README. No scraping. Use plain HTTP downloads or `nflreadpy` (MIT); `nfl_data_py` is archived, so don't use it.
- **Seasons:** focus on the current season (2026). Include 2025 and 2024 as historical. Past seasons are fetched once and then frozen.
- **Architecture:** the Python package is rebuilt on nflverse with its logic kept and fixed. A FastAPI service exposes it, and a web front end calls the API. Everything runs as an APP at `nfl.apps.ravicorrie.com` in the portfolio's docker-compose.apps.yml, on its own network (caddy-only ingress, like Encore). No database server: versioned parquet/SQLite files on a volume are enough for ~1,850 rows per season.
- **Refresh job:** a scheduled job in its own container or a sidecar.
  - Schedule: in season (Sept–mid-Feb) daily around 10:00 UTC; offseason weekly.
  - Fetch only the current season's files, using conditional GETs.
  - Validate before swapping: required columns present, row-count floor, no large shrink.
  - Write versioned files and swap atomically.
  - On failure, keep serving the last good data. The UI shows "Data as of <date>".

## Python toolkit fixes (keep the owner's logic and API shape where sensible)
- PlayerData loads from stored nflverse data and joins on `player_id`, not on names. Fix: no mixed seasons, no comma or dot parsing bugs, no traded-player double counting, no same-name merges, no hardcoded column drops. No .xlsx litter.
- PlayerStats:
  - Keep the configurable scoring (default full PPR) and the head-to-head and team-vs-team comparisons.
  - Keep the starters/bench rule (bench points halved, zero if under 9), documented and made optional.
  - Use a single scoring defaults dict, merging partial overrides.
  - A missing player raises a clear error instead of silently scoring 0.
  - Use a consistent games-played source.
  - Validate default scoring against nflverse `fantasy_points_ppr`; differences must be explained.
- PlayerVisualizer: no mutation of shared data, no `cm.get_cmap`, no f-string SQL, and guard `shapiro` with fewer than 3 values. Remove the unused ANOVA import or implement it honestly.
- Add requirements/pyproject, a .gitignore, tests (pytest) for scoring and the key bug regressions, and a README that matches reality.

## App features
- **Player picker:** 2–4 players, name search, filters for position/position group and season.
- **Scoring:** PPR / Half / Standard presets plus custom values.
- **Side-by-side table:** totals and per-game, with the best value per row highlighted.
- **Weekly fantasy-points chart:** one line per player, with consistency stats (std dev, boom/bust weeks).
- **Radar chart:** percentiles within position.
- **Team vs. team (trade/lineup) analyzer:** uses the starters/bench rule as an option.
- **"Find similar players":** distance on z-scored per-game stats, within position.
- **Leaderboard** view, plus "Data as of" and the nflverse credit.
- **Headshots:** skip or use sparingly (unlicensed). No team logos.

## Look
Its own clean, sports-data identity. It should not look like a generic AI/shadcn template, and doesn't need to match the portfolio's Billboard style. Must be responsive and phone-friendly.

## Portfolio entry
APP project, slug `nfl` (or matching the subdomain): a blurb on what it does, the data pipeline, fixes, stack, a GitHub link, and a cover screenshot. It uses the portfolio's normal project fields.

## Non-goals
Live in-game data, user accounts, paid APIs.
