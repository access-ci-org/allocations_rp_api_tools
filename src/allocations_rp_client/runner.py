"""One pass over every queue the backend handles."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from allocations_rp_api_sdk import (
    AuthenticationError,
    Client,
    NotificationVersionConflictError,
    PermissionDeniedError,
    RevisionConflictError,
    RPAPIError,
)

from .backend import SiteBackend
from .journal import Journal, Writer
from .outcomes import Skip
from .queues import QUEUES, SHOW_HELD, Context, QueueSpec, Unit

log = logging.getLogger("allocations_rp_client")

FATAL = (AuthenticationError, PermissionDeniedError)
STALE = (RevisionConflictError, NotificationVersionConflictError)


class OutcomeRejected(Exception):
    """The backend returned an outcome its queue does not accept."""


class ReadOnlyKey(Exception):
    """A real pass was started with a read-only API key. Only a dry run can use one."""


@dataclass(frozen=True)
class Failure:
    """One item that could not be answered."""

    queue: str
    ids: Mapping[str, Any]
    error: str
    error_type: str
    request_id: str | None = None


@dataclass
class QueueReport:
    """What happened on one queue in one pass."""

    name: str
    handled: int = 0
    skipped: int = 0
    stale: int = 0
    failed: int = 0
    planned: int = 0
    not_handled: bool = False
    empty: bool = False


@dataclass
class PassReport:
    """The result of ``SyncRunner.run_once``."""

    dry_run: bool = False
    queues: list[QueueReport] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def handled(self) -> int:
        return sum(q.handled for q in self.queues)

    def queue(self, name: str) -> QueueReport:
        return next(q for q in self.queues if q.name == name)

    def summary(self) -> str:
        lines = []
        for q in self.queues:
            if q.not_handled:
                lines.append(f"{q.name}: not handled")
            elif q.empty:
                lines.append(f"{q.name}: nothing to do")
            elif self.dry_run:
                lines.append(f"{q.name}: planned {q.planned}")
            else:
                lines.append(
                    f"{q.name}: handled {q.handled}, skipped {q.skipped}, stale {q.stale}, failed {q.failed}"
                )
        for f in self.failures:
            where = ", ".join(f"{k}={v}" for k, v in f.ids.items() if v is not None)
            request = f" (request {f.request_id})" if f.request_id else ""
            lines.append(f"FAILED {f.queue} {where}: {f.error_type}: {f.error}{request}")
        return "\n".join(lines)


class SyncRunner:
    """Works the queues in a safe order and answers each item the contract's way."""

    def __init__(
        self,
        rp: Client,
        backend: SiteBackend,
        *,
        journal: Journal,
        page_size: int = 100,
        queues: Iterable[str] | None = None,
        dry_run: bool = False,
        missing: Literal["clear", "disable"] | None = None,
        missing_comment: str | None = None,
    ) -> None:
        known = {spec.name for spec in QUEUES}
        chosen = None if queues is None else set(queues)
        if chosen is not None and chosen - known:
            raise ValueError(f"unknown queues {sorted(chosen - known)}; known queues are {sorted(known)}")
        self._specs = tuple(s for s in QUEUES if chosen is None or s.name in chosen)
        self._rp = rp
        self._backend = backend
        self._page_size = page_size
        self._dry_run = dry_run
        self._journal = journal
        self._ctx = Context(rp, Writer(journal), missing, missing_comment)

    def run_once(self) -> PassReport:
        """Run one pass. Auth failures raise; every other failure lands in the report.

        A read-only key raises ``ReadOnlyKey`` before the backend is called, so the
        site never does work whose answer would be refused. A dry run accepts one.

        A real pass holds the journal's lock. If another pass holds it, this one
        raises ``PassAlreadyRunning`` before it reads anything. A dry run takes no lock.
        """
        if self._dry_run:
            return self._pass()
        with self._journal.single_pass():
            return self._pass()

    def _pass(self) -> PassReport:
        site = self._rp.me()
        if site.key_access == "read" and not self._dry_run:
            raise ReadOnlyKey(
                f"the API key for {site.site_name} is read-only: run with dry_run=True (--dry-run), "
                "or use a key with full access"
            )
        listed = {t.path for t in self._rp.tasks.todo(**SHOW_HELD)} | {n.path for n in self._rp.notifications.summary()}
        report = PassReport(dry_run=self._dry_run)
        for spec in self._specs:
            queue = QueueReport(spec.name)
            report.queues.append(queue)
            if not self._implements(spec):
                queue.not_handled = True
            elif not spec.every_pass and not any(p.endswith(spec.route_suffix) for p in listed):
                queue.empty = True
            else:
                self._work_queue(spec, queue, report)
        return report

    def _implements(self, spec: QueueSpec) -> bool:
        mine = getattr(type(self._backend), spec.method, None)
        return mine is not None and mine is not getattr(SiteBackend, spec.method, None)

    def _work_queue(self, spec: QueueSpec, queue: QueueReport, report: PassReport) -> None:
        try:
            for item in spec.open(self._rp, self._page_size):
                for unit in spec.units(item):
                    self._work_unit(spec, unit, queue, report)
        except FATAL:
            raise
        except RPAPIError as error:
            self._fail(spec, {}, error, queue, report)

    def _work_unit(self, spec: QueueSpec, unit: Unit, queue: QueueReport, report: PassReport) -> None:
        if self._dry_run:
            queue.planned += 1
            return
        try:
            outcome = spec.adapt(getattr(self._backend, spec.method)(*unit.args))
            if not isinstance(outcome, spec.accepts):
                accepted = ", ".join(t.__name__ for t in spec.accepts)
                raise OutcomeRejected(f"{spec.method} returned {outcome!r}; {spec.name} accepts {accepted}")
            if isinstance(outcome, Skip):
                queue.skipped += 1
                log.info("%s skipped %s", spec.name, dict(unit.ids))
                return
            if spec.answer is not None and not spec.answer(self._ctx, unit, outcome):
                queue.skipped += 1
                log.info("%s unchanged %s", spec.name, dict(unit.ids))
                return
            queue.handled += 1
            log.info("%s handled %s with %s", spec.name, dict(unit.ids), type(outcome).__name__)
        except FATAL:
            raise
        except STALE as error:
            queue.stale += 1
            log.warning("%s stale %s: %s", spec.name, dict(unit.ids), error)
        except Exception as error:
            self._fail(spec, unit.ids, error, queue, report)

    @staticmethod
    def _fail(spec: QueueSpec, ids: Mapping[str, Any], error: Exception, queue: QueueReport, report: PassReport) -> None:
        queue.failed += 1
        failure = Failure(spec.name, dict(ids), str(error), type(error).__name__, getattr(error, "request_id", None))
        report.failures.append(failure)
        log.error("%s failed %s: %s: %s", spec.name, dict(ids), failure.error_type, failure.error)
