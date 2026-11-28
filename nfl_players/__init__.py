"""NFL player stats toolkit built on nflverse data (CC-BY-4.0)."""

from .data import PlayerData
from .scoring import DEFAULT_SCORING, PRESETS, fantasy_points, merge_scoring
from .stats import AmbiguousPlayerError, PlayerNotFoundError, PlayerStats

__version__ = "2.0.0"


def __getattr__(name):  # PlayerVisualizer needs the optional matplotlib extra
    if name == "PlayerVisualizer":
        from .visualizer import PlayerVisualizer

        return PlayerVisualizer
    raise AttributeError(name)


__all__ = [
    "PlayerData", "PlayerStats", "PlayerVisualizer", "PlayerNotFoundError", "AmbiguousPlayerError",
    "DEFAULT_SCORING", "PRESETS", "fantasy_points", "merge_scoring",
]
