"""What the API has waiting for the site: the data behind a ``status`` command."""

from __future__ import annotations

from dataclasses import dataclass

from allocations_rp_api_sdk import Client
from allocations_rp_api_sdk import models as m


@dataclass(frozen=True)
class SiteStatus:
    """The site's identity and every queue with work in it."""

    me: m.SiteResponse
    tasks: tuple[m.TaskSummary, ...]
    notifications: tuple[m.NotificationSummary, ...]

    @property
    def pending(self) -> int:
        return sum(t.count for t in self.tasks) + sum(n.count for n in self.notifications)

    def summary(self) -> str:
        lines = [f"{self.me.site_name} ({self.me.organization_name}), API {self.me.api_version}"]
        queues = [(t.task, t.count) for t in self.tasks] + [(n.notification, n.count) for n in self.notifications]
        lines += [f"  {name}: {count}" for name, count in queues] or ["  nothing waiting"]
        return "\n".join(lines)


def site_status(rp: Client) -> SiteStatus:
    """Read ``/me``, the task list and the notification summary. Writes nothing."""
    return SiteStatus(
        me=rp.me(),
        tasks=tuple(rp.tasks.todo()),
        notifications=tuple(rp.notifications.summary()),
    )
