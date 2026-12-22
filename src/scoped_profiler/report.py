from __future__ import annotations

import shutil
from collections.abc import Sequence
from typing import TYPE_CHECKING

from .colors import BOLD, DIM, heat, paint

if TYPE_CHECKING:
    from .core import LineStats

HEADERS = ("Code", "Memory", "+/- Memory", "CPU time")
MIN_CODE_WIDTH = 30


def format_bytes(size: int, *, signed: bool = False) -> str:
    sign = ("+" if size > 0 else "-" if size < 0 else "") if signed else ""
    value = float(abs(size))
    if value < 1024:
        return f"{sign}{value:.0f} B"
    for unit in ("KiB", "MiB"):
        value /= 1024
        if value < 1024:
            return f"{sign}{value:.1f} {unit}"
    return f"{sign}{value / 1024:.2f} GiB"


def format_cpu(ns: int) -> str:
    return f"{ns / 1e9:.2f} s" if ns >= 1e9 else f"{ns / 1e6:.3f} ms"


def _code_cells(lines: Sequence[LineStats], max_width: int) -> list[str]:
    sources = [line.code.expandtabs(4) for line in lines]
    indent = min(len(s) - len(s.lstrip()) for s in sources)
    number_width = len(str(lines[-1].lineno))
    cells = []
    for line, source in zip(lines, sources, strict=True):
        cell = f"{line.lineno:>{number_width}}  {source[indent:]}"
        cells.append(cell if len(cell) <= max_width else cell[: max_width - 1] + "…")
    return cells


def render(title: str, lines: Sequence[LineStats], *, colors: bool, width: int | None = None) -> str:
    """Build the table. ``lines`` must not be empty."""
    width = width or shutil.get_terminal_size((120, 24)).columns

    numbers = [
        (format_bytes(line.memory), format_bytes(line.memory_delta, signed=True), format_cpu(line.cpu_ns))
        for line in lines
    ]
    total = (
        format_bytes(max(line.memory for line in lines)),
        format_bytes(sum(line.memory_delta for line in lines), signed=True),
        format_cpu(sum(line.cpu_ns for line in lines)),
    )
    number_widths = [max(map(len, column)) for column in zip(HEADERS[1:], total, *numbers, strict=True)]

    # Every column takes 3 extra characters (padding and border), plus the closing border.
    max_code_width = max(MIN_CODE_WIDTH, width - sum(number_widths) - 3 * len(HEADERS) - 1)
    codes = _code_cells(lines, max_code_width)
    total_label = "Total (peak memory)"
    widths = [max(len(HEADERS[0]), len(total_label), *map(len, codes)), *number_widths]

    def style(text: str, ansi: str) -> str:
        return paint(text, ansi) if colors else text

    def rule(left: str, middle: str, right: str) -> str:
        return style(left + middle.join("─" * (w + 2) for w in widths) + right, DIM)

    def row(cells: Sequence[str], styles: Sequence[str]) -> str:
        border = style("│", DIM)
        padded = [cells[0].ljust(widths[0]), *(c.rjust(w) for c, w in zip(cells[1:], widths[1:], strict=True))]
        body = border.join(f" {style(cell, ansi)} " for cell, ansi in zip(padded, styles, strict=True))
        return f"{border}{body}{border}"

    max_delta = max(line.memory_delta for line in lines)
    max_cpu = max(line.cpu_ns for line in lines)

    output = [
        style(title, BOLD),
        rule("┌", "┬", "┐"),
        row(HEADERS, [BOLD] * 4),
        rule("├", "┼", "┤"),
    ]
    for line, code, cells in zip(lines, codes, numbers, strict=True):
        memory_heat = heat(line.memory_delta, max_delta)
        output.append(row((code, *cells), [memory_heat] * 3 + [heat(line.cpu_ns, max_cpu)]))
    output += [
        rule("├", "┼", "┤"),
        row((total_label, *total), [BOLD] * 4),
        rule("└", "┴", "┘"),
    ]
    return "\n".join(output)
