"""Throttled progress reporting for long drive-test runs."""

from __future__ import annotations

import time


class ProgressReporter:
    """Forward stage/count updates to a UI sink without flooding it.

    ``sink`` is called with keyword arguments ``stage``, ``detail``, ``value``
    and ``maximum``. ``pump()`` is compatible with the existing zero-argument
    ``progress_callback`` used by the scratch store.
    """

    def __init__(self, sink=None, throttle_ms=200):
        self.sink = sink
        self.throttle_ms = max(0, int(throttle_ms))
        self._last = -float("inf")

    def report(self, stage=None, detail="", value=None, maximum=None, force=False):
        now = time.monotonic() * 1000.0
        if not force and self.throttle_ms and (now - self._last) < self.throttle_ms:
            return
        self._last = now
        if callable(self.sink):
            self.sink(
                stage=stage,
                detail=detail,
                value=value,
                maximum=maximum,
            )

    def pump(self):
        """Legacy zero-argument callback hook."""
        self.report()

    def finish(self, detail=""):
        self._last = time.monotonic() * 1000.0
        if callable(self.sink):
            self.sink(stage="Finished", detail=detail, value=None, maximum=None)
