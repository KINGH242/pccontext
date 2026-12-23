"""Reading many reference scripts from a service that gives one per request."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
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
            with self._lock:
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

        scripts.update(zip(missing, fetched, strict=True))
        return scripts

    def _fetch_one(self, script_hash: str) -> Any:
        script = self.patiently(lambda: self._fetch(script_hash))
        # Kept at once, so that a failure elsewhere in the batch does not lose it.
        with self._lock:
            self._cache[script_hash] = script
        return script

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
        # Another thread can put the time off while this one sleeps.
        while (pause := self._resume_at - time.monotonic()) > 0:
            time.sleep(pause)


def _retry_after(error: Exception) -> Optional[float]:
    """The seconds a service asked to wait, when it said.

    Read from the error's ``retry_after``, or from the response the error carries. The
    header holds either seconds or an HTTP date.
    """
    value = getattr(error, "retry_after", None)
    if value is None:
        headers = getattr(error.args[0] if error.args else None, "headers", None)
        value = headers.get("Retry-After") if headers else None
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            until = parsedate_to_datetime(value)
        except ValueError:
            return None
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        seconds = (until - datetime.now(UTC)).total_seconds()
    return min(seconds, MAX_RETRY_AFTER) if seconds > 0 else None
