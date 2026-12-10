"""Idempotency keys that survive a crash.

Every write that takes an ``Idempotency-Key`` goes through ``Writer.send``. It
fingerprints the intent, asks the ``Journal`` for that fingerprint's key
(creating one the first time), sends the write with it, and forgets the row
once the outcome is known. A crash or transport failure leaves the row, so the
next pass sends the same intent with the same key and the server replays the
first result instead of applying it twice.

Keys expire server side after 24 hours, so rows older than 23 hours are
dropped and the intent gets a fresh key.

The journal file also carries the lock that keeps two passes from running at
once (``Journal.single_pass``).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

try:
    import fcntl
except ImportError:  # Windows has no flock, so passes there are not locked
    fcntl = None  # type: ignore[assignment]

from allocations_rp_api_sdk import APIStatusError

T = TypeVar("T")

KEY_LIFETIME_SECONDS = 23 * 60 * 60


class PassAlreadyRunning(Exception):
    """Another pass holds the journal's lock. Nothing was read or written."""


def fingerprint(operation: str, target: tuple[Any, ...], body: Any, revision: str | None) -> str:
    """A stable hash of what a write means: the operation, its path arguments, body and revision."""
    document = {"operation": operation, "target": list(target), "body": body, "revision": revision}
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


class Journal:
    """Pending idempotency keys in SQLite. ``Journal(":memory:")`` for tests, a file path for real runs."""

    def __init__(self, path: str = ":memory:", *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock_path = None if path == ":memory:" else f"{path}.lock"
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS pending_writes ("
            "fingerprint TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL, "
            "operation TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        self._db.execute("DELETE FROM pending_writes WHERE created_at < ?", (self._cutoff(),))

    def _cutoff(self) -> float:
        return self._clock() - KEY_LIFETIME_SECONDS

    def key_for(self, fingerprint: str, operation: str) -> str:
        """The key for this intent: the stored one if it is still young, else a new one."""
        row = self._db.execute(
            "SELECT idempotency_key FROM pending_writes WHERE fingerprint = ? AND created_at >= ?",
            (fingerprint, self._cutoff()),
        ).fetchone()
        if row:
            return row[0]
        key = str(uuid.uuid4())
        self._db.execute(
            "INSERT OR REPLACE INTO pending_writes VALUES (?, ?, ?, ?)",
            (fingerprint, key, operation, self._clock()),
        )
        return key

    def forget(self, fingerprint: str) -> None:
        self._db.execute("DELETE FROM pending_writes WHERE fingerprint = ?", (fingerprint,))

    def pending(self) -> int:
        """How many writes have a key but no known outcome."""
        return self._db.execute("SELECT COUNT(*) FROM pending_writes").fetchone()[0]

    @contextlib.contextmanager
    def single_pass(self) -> Iterator[None]:
        """Hold the pass lock, or raise ``PassAlreadyRunning`` if another process has it.

        The lock is ``flock`` on ``<journal>.lock``. The system drops it when the
        holder exits, however it exits, so a crashed pass never leaves it behind.
        An in-memory journal has no file and is not locked.
        """
        if self._lock_path is None or fcntl is None:
            yield
            return
        with open(self._lock_path, "a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PassAlreadyRunning(
                    f"another pass is running (it holds {self._lock_path}); this one did nothing"
                ) from None
            yield

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Journal:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def outcome_is_known(error: BaseException) -> bool:
    """Whether a failed write definitely did not apply, so its key can be dropped.

    A 4xx other than 429 was refused before anything changed. A transport
    failure, a 429, a 5xx or an unparsable response leaves the outcome unknown,
    so the key stays and the next pass replays it.
    """
    return isinstance(error, APIStatusError) and error.status < 500 and error.status != 429


class Writer:
    """Sends keyed writes through the journal."""

    def __init__(self, journal: Journal) -> None:
        self._journal = journal

    def send(
        self,
        operation: str,
        call: Callable[[str], T],
        *,
        target: tuple[Any, ...] = (),
        body: Any = None,
        revision: str | None = None,
    ) -> T:
        """Run ``call(key)`` with the journal's key for this intent."""
        digest = fingerprint(operation, target, body, revision)
        key = self._journal.key_for(digest, operation)
        try:
            result = call(key)
        except BaseException as error:
            if outcome_is_known(error):
                self._journal.forget(digest)
            raise
        self._journal.forget(digest)
        return result
