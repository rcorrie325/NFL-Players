# NFL Players: fantasy comparison toolkit and web app

Compare NFL players for fantasy football. The project has two parts:

- **`nfl_players`**, a Python toolkit (`PlayerData`, `PlayerStats`, `PlayerVisualizer`) for scoring and comparing players with configurable fantasy scoring.
- **A web app** (FastAPI and a React front end) for comparing 2 to 4 players side by side. It shows weekly charts, consistency, within-position percentiles and similar players, and it has a trade/lineup analyzer and a leaderboard.

It covers the current season (2026) plus 2025 and 2024, regular season only.

**Data: [nflverse](https://github.com/nflverse/nflverse-data) (CC-BY-4.0).** Player stats come from the nflverse-data `stats_player` release. Nothing is scraped. The app shows this credit and a "Data as of" date in its footer.

## How the data stays current

A refresh job (`python -m nfl_players.refresh`) keeps local copies of `stats_player_reg_{season}.parquet` and `stats_player_week_{season}.parquet`.

- **Conditional requests.** The job reads the release's asset list with `If-None-Match` and only downloads a file whose `updated_at` changed. If the API is unavailable, it falls back to conditional GETs (ETag / Last-Modified) on the download URLs.
- **Frozen past seasons.** Past seasons are downloaded once and then left alone. Only the current season is refreshed. `--force` re-downloads everything.
- **Validation before use.** The job checks for the required columns and the right `season`, at least 300 rows, and no more than 5% fewer rows than the version being replaced. It also rejects files that aren't parquet, such as an HTML error page.
- **Atomic swap.** Each update goes into a new `seasons/<year>/versions/<timestamp>/` directory, and the `current` symlink is switched with `os.replace`. The last 3 versions are kept.
- **Safe failure.** If a download or validation fails, the previous version stays live. The error is recorded in `state.json` and the app keeps serving.
- **Schedule.** In season (Sept 1 to Feb 15) it runs daily at 10:00 UTC. Otherwise it runs weekly, on Tuesdays at 10:00 UTC. It also runs once at start-up.
- **Repeatable.** Running it again when nothing upstream has changed downloads nothing and changes nothing; only `last_checked` is updated.

The current season is computed: September starts a new season. You can override it with `NFL_CURRENT_SEASON` and `NFL_SEASONS` (e.g. `2024,2025,2026`).

```
/data/state.json                         last_checked, data_as_of, per-season outcome / last_error
/data/seasons/2026/current -> versions/20261128T213945Z
/data/seasons/2026/versions/<id>/{stats_player_reg_2026.parquet, stats_player_week_2026.parquet, meta.json}
```

## Run it locally (Docker)

```bash
docker compose up -d --build      # app on http://127.0.0.1:18090
docker compose logs -f refresh    # first run downloads ~3 MB
```

Both services use one image with two commands, and they share the `nfl-data` volume. The app mounts the volume read-only. The containers run as a non-root user with a read-only root filesystem and no capabilities.

| Variable | Default | Purpose |
|---|---|---|
| `NFL_DATA_DIR` | `/data` (image), `./data` (dev) | stored data |
| `NFL_HOME_URL` | `https://ravicorrie.com/projects/nfl` | the header's "← Ravi Corrie" back link (also `VITE_HOME_URL` at build time) |
| `NFL_RELEASE_API`, `NFL_DOWNLOAD_BASE` | nflverse URLs | upstream (point at a bad URL to test failure handling) |
| `NFL_SEASONS`, `NFL_CURRENT_SEASON` | computed | which seasons to keep |
| `NFL_MIN_ROWS_REG`, `NFL_MIN_ROWS_WEEK` | 300 | validation row floors |

## Use the toolkit from Python

```bash
pip install -e ".[viz,test]"
python -m nfl_players.refresh --once --data-dir data
```

```python
from nfl_players import PlayerData, PlayerStats

data = PlayerData(data_dir="data")              # current season + the two before it
gibbs = PlayerStats("Jahmyr Gibbs", data)       # a name or an nflverse player_id
lamb = PlayerStats("CeeDee Lamb", data)
gibbs.calculate_Points()                        # PPR points per game
gibbs.points_per_game({"receptions_score": 0.5})  # partial overrides merge with the defaults
print(PlayerStats.compare_players(gibbs, lamb))
PlayerStats.group_points([gibbs], starters=[], bench_rule=True)
```

The old module names (`Player_data.py`, `Player_Stats.py`, `Data_Visualizer.py`) still import.

**Scoring.** The default is full PPR: 0.04 per passing yard, 4 per passing TD, -2 per interception, 0.1 per rushing and receiving yard, 6 per rushing and receiving TD, 1 per reception, -2 per fumble lost, 2 per 2-pt conversion, 6 per special-teams TD, and 0 per sack. The presets are `ppr`, `half` and `standard`.

**Bench rule** (optional, from the original code). A non-starter's per-game average is halved, and counts as 0 if the halved value is under 9.

## API

All endpoints are under `/api`. Interactive docs are at `/api/docs`.

| Endpoint | What it returns |
|---|---|
| `GET /health` | status, loaded seasons, data_as_of |
| `GET /meta` | seasons (max week, frozen), data_as_of, last_checked, attribution, scoring presets and labels, limits |
| `GET /players?q=&position=&season=` | name search (max 50 results) |
| `GET /players/{id}?season=&preset=&<scoring key>=` | totals, per-game stats, weekly series, consistency |
| `POST /compare` `{season, player_ids[2..4], scoring:{preset, overrides}}` | table rows, weekly series, consistency, percentiles |
| `POST /team-compare` `{team1:{player_ids, starters}, team2, bench_rule, scoring}` | team totals and the per-player breakdown |
| `GET /similar/{id}?metric=cosine\|euclidean&k=` | nearest players in the same position group (z-scored per-game stats) |
| `GET /leaderboard?position=&sort=points\|ppg&min_games=&limit=` | ranked players under the given scoring |

Inputs are validated with pydantic: id patterns, value ranges, at most 4 players to compare and at most 12 per team, and known scoring keys only. There is no database and no SQL. The data is held in memory as pandas frames and reloaded within 30 s of a refresh.

## Tests

```bash
pytest                                  # 61 tests
NFL_DATA_DIR=data pytest tests/test_nflverse_validation.py   # also check every stored season
cd web && npm ci && npm run build       # typecheck and build the front end
```

The tests cover:
- scoring math, presets and partial overrides;
- the team and bench rule;
- regressions for each bug listed below;
- refresh safety: a mock upstream with garbage, missing columns, shrinkage, the wrong season and the network down;
- the API, including validation and 404/503 responses.

**Scoring validation.** With the default PPR settings, our points equal nflverse's `fantasy_points_ppr` exactly (within 0.01) for every player and every week in 2024, 2025 and 2026. The standard preset equals `fantasy_points` exactly. The owner's original scoring had no special-teams TD term. Without it, the only difference from nflverse is exactly 6 points per return TD, and a test checks that. Fumbles use nflverse's definition: fumbles lost on sacks, runs and catches. `fumbles_lost_total` also includes fumbles on returns and would differ for about 1.5% of players.

## What was fixed in the original code

- **Mixed seasons.** Only the passing URL was pinned to 2024, so the other sources served a different season. Now one season is loaded explicitly.
- **Commas in receiving yards.** Commas weren't stripped, so 1,000+ yard receivers parsed as NaN and got 0 yard points. The **period stripping** (`replace('\.', '')`) turned a 4.5 rushing average into 45. Data now arrives typed (parquet). Text input goes through `to_number`, which removes thousands separators and keeps decimals.
- **Joins on names.** Outer merges on name strings double counted traded players (a cartesian product of their team rows) and merged different players who share a name. Joins are now on `player_id`. Duplicate rows for a player-season are summed once, and same-name players stay separate; an ambiguous name raises an error that lists the ids.
- **Scraper fragility.** The hardcoded `drop(columns=...)` lists raised KeyErrors, name parsing was fragile, only the first footballdb page was read, there was no User-Agent (PFR returned 403), and the code wrote `.xlsx` files on every run. The scraper is gone.
- **`PlayerStats`:**
  - Games played depended on merge order (`Games`/`Games_y`/`Games_x`); it now always comes from the nflverse `games` column.
  - A missing player silently scored 0; it now raises `PlayerNotFoundError`.
  - The scoring defaults were copied three times, and a partial override raised a `KeyError` that was swallowed, scoring the player as `None` or 0. There is now one defaults dict, with overrides merged.
  - The `score1 < score2` branch could never run after a descending sort, and has been removed.
  - The undocumented bench rule is now documented and optional.
- **`PlayerVisualizer`:**
  - `clean_numeric_columns` coerced `Player`/`Position` to NaN on the shared DataFrame, which broke `PlayerStats` lookups. It now works on a copy and leaves text columns alone.
  - The SQLite copy was taken before cleaning and queried with f-string SQL; both are gone.
  - `cm.get_cmap` (removed in matplotlib 3.9) is replaced by `matplotlib.colormaps`.
  - Shapiro-Wilk is skipped for fewer than 3 values.
  - The unused `f_oneway` import is removed.
- **Data quality.** The nflverse season file has one team-level row with no `player_id` (games = 272); it is dropped.

## Architecture

```
nflverse-data release ──(refresh job: conditional GET, validate, atomic swap)──► /data volume
                                                                                   │ (read-only)
browser ──► app container: FastAPI /api/* + static React build (same origin) ◄─────┘
               └─ nfl_players: PlayerData (pandas) → PlayerStats / scoring → analysis
```

- `nfl_players/scoring.py`: scoring defaults, presets, and vectorised `fantasy_points`.
- `nfl_players/data.py`: `PlayerData`, which loads, normalises and de-duplicates the data, keyed on `player_id`.
- `nfl_players/stats.py`: `PlayerStats`, comparisons, the bench rule and consistency.
- `nfl_players/analysis.py`: the leaderboard, within-position percentiles and similar players.
- `nfl_players/refresh.py`: the refresh job and its schedule. `nfl_players/store.py`: the on-disk layout.
- `nfl_players/api/app.py`: the FastAPI app, security headers and the static front end.
- `web/`: Vite, React and TypeScript, with hand-drawn SVG charts (y axes start at 0, there's a table view for each chart, and marker shapes as well as colors identify players). Fonts are Barlow and Barlow Condensed, self-hosted via Fontsource (OFL).

The chart palette was validated for color-vision deficiency in both light and dark themes. There are no team logos, and headshots are deliberately not used.

## License

Code: MIT (see LICENSE). Data: nflverse, CC-BY-4.0.
