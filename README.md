# scoped-profiler

Wrap a piece of Python code in a context manager and get a colored, line-by-line report of its
**memory** and **CPU** usage in your terminal, through standard `logging`.

```python
import time

from scoped_profiler import profiler


def cpu_heavy():
    return sum(i * i for i in range(2_000_000))


def main():
    with profiler("sample"):
        small = b"x" * (5 * 1024 * 1024)
        medium = b"x" * (40 * 1024 * 1024)
        large = b"x" * (100 * 1024 * 1024)
        cpu_heavy()
        time.sleep(0.5)
        del large
        for i in range(3):
            medium += small


if __name__ == "__main__":
    main()
```

![demo_image](https://raw.githubusercontent.com/Ivo-Donchev/scoped-profiler/master/image.png)


In a terminal the rows are colored on a gradient: the line that allocated the most memory is **red**, the
lightest ones are **green**, and everything between is shaded in proportion. The CPU column has its own
gradient, so a line that is light on memory but heavy on CPU still stands out.

## Installation

```
pip install scoped-profiler
```

Requires CPython 3.12+ (it is built on [`sys.monitoring`](https://docs.python.org/3/library/sys.monitoring.html)).

## Columns

| Column | Meaning |
|---|---|
| Code | Line number and source. Only executed lines are listed. |
| Memory | Memory of the whole process (RSS) after the line ran. For lines that ran many times: the highest value. |
| +/- Memory | How much the line increased or decreased it. Summed if the line ran many times. |
| CPU time | User + system CPU time of the process while the line ran. Summed if the line ran many times. |

## Options

```python
with profiler(
    "import users",  # label shown in the title
    logger="my.app",  # logger name or instance, default: "scoped_profiler"
    level=logging.DEBUG,  # default: logging.INFO
    colors=False,  # default: auto (terminal, NO_COLOR, FORCE_COLOR)
    enabled=DEBUG,  # False turns it into a no-op
) as prof:
    ...

prof.lines  # list of LineStats(lineno, code, hits, memory, memory_delta, cpu_ns)
```

### Logging

With the default logger the report shows up without any setup: if logging isn't configured it is printed to
stderr. Silence it with `logging.getLogger("scoped_profiler").setLevel(logging.WARNING)`.

A logger you pass yourself follows the usual level rules, so make sure `level` is enabled for it.

Colors are decided once per report. If you log to a terminal *and* to a file, the file gets the color codes
too - use `colors=False` to avoid that.

## Good to know

- Functions called from the block are not listed line by line. Their cost goes to the line that calls them, and
  they run without any tracing overhead.
- Memory is what the operating system reports, so it includes C extensions such as NumPy. It also means that small
  allocations often show `0 B` (Python reuses memory it already has), and that `del` doesn't always give
  memory back right away, especially on macOS.
- Memory and CPU are measured for the whole process, so other threads (or other asyncio tasks, during an
  `await`) are included.
- On Windows the CPU clock only advances about every 16 ms, so faster lines show either `0.000 ms` or one full step.
- Each executed line costs roughly 5-10 µs of bookkeeping on Linux (more elsewhere), and a few µs of it end up in
  the CPU column. That is noise for normal lines, but it inflates cheap lines in tight loops directly inside
  the block. Move such a loop into a function to measure it as a whole.

## Development

```
pip install -e ".[test]"
pytest
```

## License

MIT
