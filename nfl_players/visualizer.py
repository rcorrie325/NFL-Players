"""PlayerVisualizer: matplotlib/seaborn charts of a season's stats.

Fixes against the original Data_Visualizer.py:
- works on its own copy of the data and never coerces the Player/Position
  text columns to NaN (that mutation broke PlayerStats name lookups);
- no SQLite copy (it was taken before cleaning) and no f-string SQL: column
  names are checked against the DataFrame and selected with pandas;
- ``matplotlib.colormaps`` instead of ``cm.get_cmap`` (removed in mpl 3.9);
- the Shapiro-Wilk test is skipped for fewer than 3 values;
- the unused ``f_oneway`` (ANOVA) import is gone.

Requires the ``viz`` extra: ``pip install .[viz]``.
"""

from __future__ import annotations

import pandas as pd

from .data import ID_COLUMNS, PlayerData

# Original scraped column names -> nflverse columns, so old calls keep working.
LEGACY_COLUMNS = {
    "Passing Yards": "passing_yards", "Passing TD": "passing_tds", "Int": "passing_interceptions",
    "Sk": "sacks_suffered", "Rush Yards": "rushing_yards", "TD": "rushing_tds", "Att": "carries",
    "Rec": "receptions", "Receiving Yards": "receiving_yards", "Receiving TD": "receiving_tds",
    "Games": "games", "Fmb": "fumbles_lost_total", "2pt Conversion": "rushing_2pt_conversions",
}


class PlayerVisualizer:
    def __init__(self, player_data: PlayerData, season: int | None = None):
        frame = player_data.season_frame(season) if season is not None else player_data.final_data
        self.data = frame.copy()  # never mutate the shared PlayerData frame
        self.clean_numeric_columns()

    def clean_numeric_columns(self) -> None:
        """Make stat columns numeric; text columns (Player, Position, team...) are left alone."""
        text = set(ID_COLUMNS) | {"Player", "Position"}
        for col in self.data.columns:
            if col in text or pd.api.types.is_numeric_dtype(self.data[col]):
                continue
            parsed = pd.to_numeric(self.data[col].astype("string").str.replace(",", "", regex=False).str.strip(), errors="coerce")
            if parsed.notna().sum() >= self.data[col].notna().sum() * 0.99:
                self.data[col] = parsed

    def _column(self, name: str) -> str:
        col = LEGACY_COLUMNS.get(name, name)
        if col not in self.data.columns:
            raise KeyError(f"Unknown stat column {name!r}")
        return col

    def _numeric(self, name: str) -> pd.Series:
        col = self._column(name)
        return pd.to_numeric(self.data[col], errors="coerce")

    @staticmethod
    def _colors(n: int):
        from matplotlib import colormaps

        cmap = colormaps["tab10"]
        return [cmap(i % cmap.N) for i in range(n)]

    def describe_stat(self, stat_column: str) -> dict:
        """Mean, median, range and (if n >= 3) a Shapiro-Wilk normality test."""
        values = self._numeric(stat_column).dropna()
        out = {"n": int(len(values))}
        if values.empty:
            return out
        out.update(mean=float(values.mean()), median=float(values.median()), range=float(values.max() - values.min()))
        if len(values) >= 3 and values.nunique() > 1:
            from scipy.stats import shapiro

            stat, p_value = shapiro(values)
            out.update(shapiro_stat=float(stat), shapiro_p=float(p_value), normal=bool(p_value > 0.05))
        return out

    def plot_stat_distribution(self, stat_column, title="Stat Distribution", bins=20, show=True):
        import matplotlib.pyplot as plt

        values = self._numeric(stat_column).dropna()
        summary = self.describe_stat(stat_column)
        print(summary)
        if values.empty:
            return None
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.hist(values, bins=bins, edgecolor="black")
        ax.set(title=title, xlabel=stat_column, ylabel="Frequency")
        ax.grid(alpha=0.5)
        if show:
            plt.show()
        return fig

    def compare_players_stat(self, stat_column, *players, show=True):
        """Bar chart of one stat for the given player names or player_ids."""
        import matplotlib.pyplot as plt

        col = self._column(stat_column)
        wanted = {str(p).casefold() for p in players}
        mask = self.data["Player"].str.casefold().isin(wanted) | self.data["player_id"].str.casefold().isin(wanted)
        rows = self.data.loc[mask, ["Player", col]].dropna(subset=[col])
        if rows.empty:
            print(f"No data found for players: {', '.join(map(str, players))}.")
            return None
        fig, ax = plt.subplots(figsize=(10, 6))
        bars = ax.bar(rows["Player"], rows[col], color=self._colors(len(rows)), edgecolor="black")
        ax.set(title=f"{stat_column} Comparison for Selected Players", ylabel=stat_column, xlabel="Player")
        ax.tick_params(axis="x", rotation=45)
        ax.grid(alpha=0.3)
        ax.legend(bars, rows["Player"], title="Players", bbox_to_anchor=(1.05, 1), loc="upper left")
        fig.tight_layout()
        if show:
            plt.show()
        return fig

    def top_players_by_stat(self, stat_column, top_n=10, show=True):
        import matplotlib.pyplot as plt

        col = self._column(stat_column)
        top = self.data[["Player", col]].dropna(subset=[col])
        top = top[top[col] > 0].sort_values(col, ascending=False).head(top_n)
        if top.empty:
            print(f"No numeric data available for column '{stat_column}'.")
            return None
        print(f"Top {top_n} by {stat_column}: mean={top[col].mean():.4f}, median={top[col].median():.4f}")
        fig, ax = plt.subplots(figsize=(12, 8))
        bars = ax.bar(top["Player"], top[col], color=self._colors(len(top)), edgecolor="black")
        ax.set(title=f"Top {top_n} Players by {stat_column}", ylabel=stat_column, xlabel="Player")
        plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
        ax.grid(alpha=0.3)
        ax.legend(bars, top["Player"], title="Players", bbox_to_anchor=(1.05, 1), loc="upper left")
        fig.tight_layout()
        if show:
            plt.show()
        return fig

    def plot_stat_heatmap(self, stat_column, group_column, title="Stat Heatmap", show=True):
        import matplotlib.pyplot as plt
        import seaborn as sns

        col = self._column(stat_column)
        group = self._column(group_column) if group_column not in self.data.columns else group_column
        data = self.data[[group, col]].dropna()
        if data.empty:
            print(f"No valid data found for column '{stat_column}' grouped by '{group_column}'.")
            return None
        heat = data.groupby(group)[col].mean().to_frame()
        fig, ax = plt.subplots(figsize=(12, 8))
        sns.heatmap(heat, annot=True, fmt=".1f", cmap="coolwarm", linewidths=0.5, ax=ax)
        ax.set(title=title, ylabel=group_column)
        if show:
            plt.show()
        return fig
