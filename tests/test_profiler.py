import logging
import re
import subprocess
import sys
import threading
import time

import psutil
import pytest

from scoped_profiler import LineStats, profiler
from scoped_profiler.colors import heat, should_use_colors
from scoped_profiler.memory import MemoryReader
from scoped_profiler.report import format_bytes, format_cpu, render

MIB = 1024 * 1024


def by_code(prof, text):
    [line] = [line for line in prof.lines if text in line.code]
    return line


def burn():
    # The CPU clock on Windows only advances every ~16 ms, so use a multiple of that.
    end = time.process_time() + 0.1
    while time.process_time() < end:
        pass


def test_reports_executed_lines_of_the_block_only():
    before = 1
    with profiler() as prof:
        a = before
        if a == 2:
            a = 3
        b = a
    _after = b
    assert [line.code.strip() for line in prof.lines] == ["a = before", "if a == 2:", "b = a"]


def test_memory_is_attributed_to_the_right_line():
    with profiler() as prof:
        data = b"x" * (64 * MIB)
        size = len(data)
    assert size
    assert by_code(prof, "data = b").memory_delta == pytest.approx(64 * MIB, rel=0.1)
    assert abs(by_code(prof, "size = len").memory_delta) < 4 * MIB
    assert by_code(prof, "data = b").memory > 64 * MIB


@pytest.mark.skipif(sys.platform == "darwin", reason="the macOS allocator may keep freed memory in the process")
def test_released_memory_is_negative():
    data = b"x" * (64 * MIB)
    with profiler() as prof:
        del data
    assert by_code(prof, "del data").memory_delta == pytest.approx(-64 * MIB, rel=0.1)


def test_memory_reader_agrees_with_psutil():
    reader = MemoryReader()
    try:
        assert reader.rss() == pytest.approx(psutil.Process().memory_info().rss, abs=4 * MIB)
    finally:
        reader.close()


def test_cpu_of_called_functions_goes_to_the_calling_line():
    with profiler() as prof:
        cheap = 1
        burn()
    assert cheap
    assert by_code(prof, "burn()").cpu_ns > 5 * by_code(prof, "cheap = 1").cpu_ns


def test_loops_are_aggregated():
    with profiler() as prof:
        for i in range(5):
            str(i)
    assert by_code(prof, "str(i)").hits == 5
    assert by_code(prof, "for i").hits == 6


def test_body_on_the_with_line():
    # fmt: off
    with profiler() as prof: burn()  # noqa: E701
    # fmt: on
    assert len(prof.lines) == 1
    assert prof.lines[0].cpu_ns > 0


def test_exception_propagates_and_is_still_reported(caplog):
    with pytest.raises(ZeroDivisionError), profiler() as prof:
        _ = 1 / 0
    assert by_code(prof, "1 / 0")
    assert "1 / 0" in caplog.text
    assert sys.monitoring.get_tool(sys.monitoring.PROFILER_ID) is None


def test_nested():
    with profiler() as outer:
        a = 1
        with profiler() as inner:
            b = 2
        c = 3
    assert a + b + c == 6
    assert [line.code.strip() for line in inner.lines] == ["b = 2"]
    assert {"a = 1", "b = 2", "c = 3"} <= {line.code.strip() for line in outer.lines}


def test_recursion_does_not_leak_into_the_outer_frame():
    def recurse(n):
        if n == 0:
            return None
        if n == 3:
            with profiler() as prof:
                recurse(n - 1)
            return prof
        value = n
        recurse(n - 1)
        return value

    prof = recurse(3)
    assert [line.code.strip() for line in prof.lines] == ["recurse(n - 1)"]
    assert prof.lines[0].hits == 1


def test_concurrent_threads():
    results = []

    def work():
        with profiler() as prof:
            for i in range(50):
                str(i)
        results.append(prof)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [by_code(prof, "str(i)").hits for prof in results] == [50] * 8
    assert sys.monitoring.get_tool(sys.monitoring.PROFILER_ID) is None


def test_generator():
    def gen():
        with profiler() as prof:
            yield 1
            yield 2
        yield prof

    *_, prof = gen()
    assert [line.code.strip() for line in prof.lines] == ["yield 1", "yield 2"]


def test_works_when_the_profiler_tool_id_is_taken():
    sys.monitoring.use_tool_id(sys.monitoring.PROFILER_ID, "other")
    try:
        with profiler() as prof:
            _ = 1
    finally:
        sys.monitoring.free_tool_id(sys.monitoring.PROFILER_ID)
    assert len(prof.lines) == 1


def test_disabled(caplog):
    with profiler(enabled=False) as prof:
        _ = 1
    assert prof.lines == []
    assert not caplog.records


def test_source_not_available():
    namespace = {"profiler": profiler}
    exec(compile("with profiler() as p:\n    x = 1\n", "<nowhere>", "exec"), namespace)
    assert [line.code for line in namespace["p"].lines] == ["<source not available>"]


def test_custom_logger_level_and_label(caplog):
    caplog.set_level(logging.DEBUG, logger="my.app")
    with profiler("import users", logger="my.app", level=logging.DEBUG):
        _ = 1
    [record] = caplog.records
    assert (record.name, record.levelno) == ("my.app", logging.DEBUG)
    assert "import users - " in record.getMessage()


def test_custom_logger_level_is_respected(caplog):
    caplog.set_level(logging.WARNING, logger="my.app")
    with profiler(logger="my.app"):
        _ = 1
    assert not caplog.records


@pytest.mark.parametrize(
    ("setup", "visible"),
    [
        ("", True),
        ("logging.basicConfig()", True),
        ("logging.basicConfig(level=logging.INFO)", True),
        ("logging.getLogger('scoped_profiler').setLevel(logging.WARNING)", False),
        ("logging.disable(logging.INFO)", False),
    ],
)
def test_visibility_with_different_logging_setups(tmp_path, setup, visible):
    script = tmp_path / "script.py"
    script.write_text(
        f"import logging\nfrom scoped_profiler import profiler\n{setup}\nwith profiler():\n    x = 1\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert result.stderr.count("x = 1") == (1 if visible else 0)


def lines_fixture():
    return [
        LineStats(9, "    a = f()", 1, 100 * MIB, 0, 1_000),
        LineStats(10, "    b = g()", 1, 150 * MIB, 50 * MIB, 5_000_000),
        LineStats(11, "    " + "long" * 100, 1, 250 * MIB, 100 * MIB, 2_500_000_000),
    ]


def test_table_is_aligned_and_fits():
    text = render("title", lines_fixture(), colors=False, width=100)
    table = text.splitlines()[1:]
    assert {len(row) for row in table} == {100}
    assert " 9  a = f()" in text
    assert "10  b = g()" in text
    assert "…" in text
    assert "+100.0 MiB" in text
    assert "2.50 s" in text


def test_colors_do_not_change_the_text():
    plain = render("title", lines_fixture(), colors=False, width=100)
    colored = render("title", lines_fixture(), colors=True, width=100)
    assert "\x1b[" in colored
    assert re.sub(r"\x1b\[[\d;]*m", "", colored) == plain


def test_heat_gradient(monkeypatch):
    monkeypatch.setenv("COLORTERM", "truecolor")

    def rgb(value):
        return tuple(map(int, re.findall(r"\d+", heat(value, 100))[2:]))

    steps = [rgb(v) for v in range(0, 101, 10)]
    assert len(set(steps)) == 11
    assert steps[0][1] > steps[0][0]  # green
    assert steps[-1][0] > steps[-1][1]  # red
    assert [s[0] for s in steps] == sorted(s[0] for s in steps)
    assert [s[1] for s in steps] == sorted((s[1] for s in steps), reverse=True)
    assert rgb(-50) == rgb(0)
    assert heat(0, 0) == heat(0, 100)


def test_should_use_colors(monkeypatch):
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert should_use_colors(True, None) is True
    assert should_use_colors(None, None) is False
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert should_use_colors(None, None) is True
    monkeypatch.setenv("NO_COLOR", "1")
    assert should_use_colors(None, None) is False


def test_formatting():
    assert format_bytes(0, signed=True) == "0 B"
    assert format_bytes(4096, signed=True) == "+4.0 KiB"
    assert format_bytes(-3 * MIB, signed=True) == "-3.0 MiB"
    assert format_bytes(2048 * MIB) == "2.00 GiB"
    assert format_cpu(1_500_000) == "1.500 ms"
