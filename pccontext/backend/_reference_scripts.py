"""Reading many reference scripts from a service that gives one per request."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Iterable, Optional

from cachetools import LRUCache

__all__ = ["ReferenceScripts"]

WORKERS = 8
"""Requests in flight at once. Few enough for the services' rate limits."""

RETRY_DELAYS = (1, 2, 4, 8, 16, 32, 60)
"""Seconds to wait before each new attempt after a 429, too many requests, that names no time."""

MAX_RETRY_AFTER = 120
"""The longest wait, in seconds, taken from a service's ``Retry-After``."""


class ReferenceScripts:
    """Reads reference scripts by hash, each one once and several at a time.

    A script never changes under its hash, so scripts already read are kept.

    Args:
        fetch: Reads one script by its hash. Called from several threads. An
            exception it raises with a ``status_code`` of 429 is tried again.
        maxsize (int): The most scripts to keep between calls.
    """

    def __init__(self, fetch: Callable[[str], Any], maxsize: int = 10_000):
        self._fetch = fetch
        self._cache: LRUCache = LRUCache(maxsize=maxsize)
        self._lock = threading.Lock()
        self._resume_at = 0.0

    def read(self, hashes: Iterable[str]) -> Dict[str, Any]:
        """The script of every hash in ``hashes``.

        Raises:
            Exception: Whatever reading a script raised first. The rest are not read.
        """
        scripts: Dict[str, Any] = {}
        missing = []
        for script_hash in dict.fromkeys(hashes):
            script = self._cache.get(script_hash)
            if script is None:
                missing.append(script_hash)
            else:
                scripts[script_hash] = script

        if len(missing) == 1:
            fetched = [self._fetch_one(missing[0])]
        elif missing:
            pool = ThreadPoolExecutor(max_workers=min(WORKERS, len(missing)))
            try:
                fetched = list(pool.map(self._fetch_one, missing))
            finally:
                pool.shutdown(cancel_futures=True)
        else:
            fetched = []

        for script_hash, script in zip(missing, fetched, strict=True):
            scripts[script_hash] = self._cache[script_hash] = script
        return scripts

    def _fetch_one(self, script_hash: str) -> Any:
        return self.patiently(lambda: self._fetch(script_hash))

    def patiently(self, request: Callable[[], Any]) -> Any:
        """What ``request`` returns, waiting and trying again while the service answers 429."""
        for delay in RETRY_DELAYS:
            self._wait_for_the_service()
            try:
                return request()
            except Exception as e:
                if getattr(e, "status_code", None) != 429:
                    raise
                # Every thread shares the service's limit, so all of them wait.
                resume_at = time.monotonic() + (_retry_after(e) or delay)
                with self._lock:
                    self._resume_at = max(self._resume_at, resume_at)
        self._wait_for_the_service()
        return request()

    def _wait_for_the_service(self) -> None:
        pause = self._resume_at - time.monotonic()
        if pause > 0:
            time.sleep(pause)


def _retry_after(error: Exception) -> Optional[float]:
    """The seconds a service asked to wait, when ``error`` carries its response and it said."""
    headers = getattr(error.args[0] if error.args else None, "headers", None)
    try:
        return min(float(headers["Retry-After"]), MAX_RETRY_AFTER) if headers else None
    except (KeyError, TypeError, ValueError):
        return None
