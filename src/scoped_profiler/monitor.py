"""
Delivers line events for single frames, using ``sys.monitoring`` (PEP 669).

Only the code object containing the ``with`` block is instrumented, so functions called
from the block run at full speed. All active profilers share one monitoring tool id.
"""

import sys
import threading
from collections.abc import Callable
from types import CodeType, FrameType

LineCallback = Callable[[int], None]

_mon = sys.monitoring
_lock = threading.Lock()
_tool_id: int | None = None
# The tuples are replaced, never mutated, so the line callback can read them without locking.
_watchers: dict[CodeType, tuple[tuple[FrameType, LineCallback], ...]] = {}


def _on_line(code: CodeType, lineno: int) -> None:
    watchers = _watchers.get(code)
    if not watchers:
        return
    # The same code can also be running in other threads or in recursive calls.
    running = sys._getframe(1)
    for frame, callback in watchers:
        if frame is running:
            callback(lineno)


def _acquire_tool() -> int:
    # PROFILER_ID is the conventional one, 3 and 4 are unassigned.
    for tool_id in (_mon.PROFILER_ID, 3, 4):
        try:
            _mon.use_tool_id(tool_id, "scoped-profiler")
        except ValueError:
            continue
        _mon.register_callback(tool_id, _mon.events.LINE, _on_line)
        return tool_id
    raise RuntimeError("scoped-profiler: all sys.monitoring tool ids are taken by other tools")


def watch(frame: FrameType, callback: LineCallback) -> None:
    global _tool_id
    with _lock:
        if _tool_id is None:
            _tool_id = _acquire_tool()
        code = frame.f_code
        _watchers[code] = (*_watchers.get(code, ()), (frame, callback))
        _mon.set_local_events(_tool_id, code, _mon.events.LINE)


def unwatch(frame: FrameType, callback: LineCallback) -> None:
    global _tool_id
    with _lock:
        code = frame.f_code
        remaining = tuple(w for w in _watchers.get(code, ()) if not (w[0] is frame and w[1] == callback))
        if remaining:
            _watchers[code] = remaining
            return
        _watchers.pop(code, None)
        if _tool_id is None:
            return
        _mon.set_local_events(_tool_id, code, _mon.events.NO_EVENTS)
        if not _watchers:
            _mon.register_callback(_tool_id, _mon.events.LINE, None)
            _mon.free_tool_id(_tool_id)
            _tool_id = None
