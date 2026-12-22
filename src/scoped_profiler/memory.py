"""Reads the resident set size (RSS) of the current process, in bytes."""

import os
import sys

if sys.platform == "linux":
    _PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")

    class MemoryReader:
        """Same source as psutil, but keeps the file open. That is >10x faster, and this runs on every line."""

        def __init__(self) -> None:
            self._fd = os.open("/proc/self/statm", os.O_RDONLY | os.O_CLOEXEC)

        def rss(self) -> int:
            return int(os.pread(self._fd, 128, 0).split(None, 2)[1]) * _PAGE_SIZE

        def close(self) -> None:
            os.close(self._fd)

else:
    import psutil

    class MemoryReader:
        def __init__(self) -> None:
            self._process = psutil.Process()

        def rss(self) -> int:
            return self._process.memory_info().rss

        def close(self) -> None:
            pass
