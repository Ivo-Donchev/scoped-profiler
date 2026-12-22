import colorsys
import os
from typing import TextIO

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"


def should_use_colors(setting: bool | None, stream: TextIO | None) -> bool:
    """
    An explicit ``setting`` wins. Otherwise honor the ``NO_COLOR`` / ``FORCE_COLOR``
    conventions, then fall back to "is the stream a terminal?".
    """
    if setting is not None:
        return setting
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    try:
        return bool(isatty and isatty())
    except ValueError:  # closed stream
        return False


def heat(value: float, maximum: float) -> str:
    """ANSI color for ``value``: green at 0 (or below), through yellow, to red at ``maximum``."""
    ratio = min(1.0, max(0.0, value / maximum)) if maximum > 0 else 0.0
    # Hue 120 degrees is green, 60 is yellow, 0 is red.
    red, green, blue = colorsys.hsv_to_rgb((1 - ratio) / 3, 0.75, 0.9)
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return f"\x1b[38;2;{round(red * 255)};{round(green * 255)};{round(blue * 255)}m"
    # Nearest color of the 6x6x6 cube in the 256-color palette.
    return f"\x1b[38;5;{16 + 36 * round(red * 5) + 6 * round(green * 5) + round(blue * 5)}m"


def paint(text: str, style: str) -> str:
    return f"{style}{text}{RESET}" if style else text
