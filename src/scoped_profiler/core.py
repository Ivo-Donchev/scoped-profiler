import linecache
import logging
import sys
import time
from dataclasses import dataclass
from types import FrameType, TracebackType
from typing import Self

from .colors import should_use_colors
from .memory import MemoryReader
from .monitor import unwatch, watch
from .report import render

DEFAULT_LOGGER = "scoped_profiler"


@dataclass(slots=True)
class LineStats:
    lineno: int
    code: str = ""
    #: How many times the line was executed.
    hits: int = 0
    #: Highest process memory (RSS) seen right after the line, in bytes.
    memory: int = 0
    #: Net change of the process memory over all executions, in bytes.
    memory_delta: int = 0
    #: CPU time (user + system, all threads) over all executions, in nanoseconds.
    cpu_ns: int = 0


class profiler:
    """
    Profile the lines inside a ``with`` block and log a table with the results::

        with profiler():
            rows = load_rows()
            result = transform(rows)

    The cost of a called function is attributed to the line that calls it.
    """

    def __init__(
        self,
        label: str | None = None,
        *,
        logger: str | logging.Logger = DEFAULT_LOGGER,
        level: int = logging.INFO,
        colors: bool | None = None,
        enabled: bool = True,
    ) -> None:
        """
        :param label: Shown in the report title.
        :param logger: Logger (name or instance) that receives the report.
        :param level: Log level of the report.
        :param colors: Force colors on/off. Default: auto (TTY, ``NO_COLOR``, ``FORCE_COLOR``).
        :param enabled: Turn the whole thing into a no-op, e.g. ``enabled=settings.DEBUG``.
        """
        self.label = label
        self.logger = logging.getLogger(logger) if isinstance(logger, str) else logger
        self.level = level
        self.colors = colors
        self.enabled = enabled
        #: Results in source order, available after the block has finished.
        self.lines: list[LineStats] = []

        self._stats: dict[int, LineStats] = {}
        self._frame: FrameType | None = None

    def __enter__(self) -> Self:
        if not self.enabled:
            return self
        if self._frame is not None:
            raise RuntimeError("This profiler is already running, create a new one with profiler()")

        frame = sys._getframe(1)
        self.lines = []
        self._stats = {}
        self._with_lineno = self._lineno = frame.f_lineno
        self._memory_reader = MemoryReader()
        self._memory = self._memory_reader.rss()
        try:
            watch(frame, self._on_line)
        except BaseException:
            self._memory_reader.close()
            raise
        self._frame = frame
        self._cpu = time.process_time_ns()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        frame = self._frame
        if frame is None:
            return
        self._record()
        unwatch(frame, self._on_line)
        self._frame = None
        self._memory_reader.close()

        # The `with` line itself is only interesting when the body is on the same line.
        if len(self._stats) > 1:
            self._stats.pop(self._with_lineno, None)

        filename = frame.f_code.co_filename
        linecache.checkcache(filename)
        for stats in self._stats.values():
            source = linecache.getline(filename, stats.lineno, frame.f_globals)
            stats.code = source.rstrip() or "<source not available>"
        self.lines = sorted(self._stats.values(), key=lambda stats: stats.lineno)

        self._log(f"{filename}:{self._with_lineno} in {frame.f_code.co_qualname}")

    def _on_line(self, lineno: int) -> None:
        """Called right before ``lineno`` runs, i.e. when the previous line is done."""
        self._record()
        self._lineno = lineno
        # Restart the clock last, so our own bookkeeping isn't charged to the line.
        self._cpu = time.process_time_ns()

    def _record(self) -> None:
        cpu = time.process_time_ns()
        memory = self._memory_reader.rss()
        stats = self._stats.get(self._lineno)
        if stats is None:
            stats = self._stats[self._lineno] = LineStats(self._lineno, memory=memory)
        stats.hits += 1
        stats.memory = max(stats.memory, memory)
        stats.memory_delta += memory - self._memory
        stats.cpu_ns += cpu - self._cpu
        self._memory = memory

    def _log(self, location: str) -> None:
        logger = self.logger
        # Without any logging setup the report would be silently dropped (INFO is below the root
        # default of WARNING). Asking for a profile means wanting to see it, so print it to stderr.
        unconfigured = not logger.hasHandlers()
        # For the same reason our own logger doesn't inherit the root level, unless it was given one.
        own_default = logger.name == DEFAULT_LOGGER and logger.level == logging.NOTSET
        if own_default:
            if self.level <= logger.manager.disable:
                return
        elif not logger.isEnabledFor(self.level):
            return

        title = f"{self.label} - {location}" if self.label else location
        # The leading newline keeps the table aligned when the log format adds a prefix.
        message = "\n" + render(title, self.lines, colors=should_use_colors(self.colors, sys.stderr))
        record = logger.makeRecord(logger.name, self.level, __file__, 0, message, (), None)
        if unconfigured:
            logging.StreamHandler().handle(record)
        else:
            logger.handle(record)
