"""Settings from a TOML file, parsed once at the boundary into a frozen dataclass."""

from __future__ import annotations

import importlib
import os
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from allocations_rp_api_sdk import Client

from .backend import SiteBackend
from .journal import Journal
from .runner import SyncRunner

SECTIONS = {
    "api": {"base_url", "site", "api_key_env"},
    "sync": {"page_size", "journal", "queues", "missing", "missing_comment"},
    "backend": {"class", "options"},
}


@dataclass(frozen=True)
class Settings:
    """Everything a run needs, read from ``config.toml``.

    The API key never sits in the file. ``api_key_env`` names the environment
    variable that holds it.
    """

    base_url: str | None = None
    site: str | None = None
    api_key_env: str = "RP_API_KEY"
    page_size: int = 100
    journal: str = "rp_client.sqlite3"
    queues: tuple[str, ...] | None = None
    missing: Literal["clear", "disable"] | None = None
    missing_comment: str | None = None
    backend_class: str | None = None
    backend_options: Mapping[str, Any] = field(default_factory=dict)
    directory: Path = Path(".")

    def client(self) -> Client:
        """A client for the configured site. Unset URL and site fall back to ``RP_API_URL`` and ``RP_API_SITE``."""
        key = os.environ.get(self.api_key_env)
        if not key:
            raise ValueError(f"set the {self.api_key_env} environment variable to your API key")
        return Client(self.base_url, self.site, key)

    def backend(self) -> SiteBackend:
        """Import ``[backend] class`` (``module:Name``) and build it with ``options``."""
        if not self.backend_class:
            raise ValueError("set [backend] class = 'module:Name' in the config file")
        module_name, _, class_name = self.backend_class.partition(":")
        if not class_name:
            raise ValueError(f"[backend] class must look like 'module:Name', not {self.backend_class!r}")
        directory = str(self.directory.resolve())
        if directory not in sys.path:
            sys.path.insert(0, directory)
        factory = getattr(importlib.import_module(module_name), class_name)
        return factory(**self.backend_options)

    def journal_path(self) -> str:
        """The journal file, relative to the config file unless it is absolute or ``:memory:``."""
        if self.journal == ":memory:" or Path(self.journal).is_absolute():
            return self.journal
        return str(self.directory / self.journal)

    def runner(self, client: Client, backend: SiteBackend | None = None, *, dry_run: bool = False) -> SyncRunner:
        """A runner with this configuration. It opens the journal file and keeps it open for the life of the process."""
        return SyncRunner(
            client,
            backend if backend is not None else self.backend(),
            journal=Journal(self.journal_path()),
            page_size=self.page_size,
            queues=self.queues,
            dry_run=dry_run,
            missing=self.missing,
            missing_comment=self.missing_comment,
        )


def load_settings(path: str | Path) -> Settings:
    """Parse a TOML file. Unknown sections or keys are an error, so a typo is not silently ignored."""
    path = Path(path)
    with path.open("rb") as handle:
        document = tomllib.load(handle)
    for section, keys in document.items():
        if section not in SECTIONS:
            raise ValueError(f"{path}: unknown section [{section}]; expected {sorted(SECTIONS)}")
        unknown = set(document[section]) - SECTIONS[section]
        if unknown:
            raise ValueError(f"{path}: unknown keys in [{section}]: {sorted(unknown)}")
    api, sync, backend = (document.get(name, {}) for name in SECTIONS)
    queues = sync.get("queues")
    missing = sync.get("missing")
    if missing not in (None, "clear", "disable"):
        raise ValueError(f"[sync] missing must be 'clear' or 'disable', not {missing!r}")
    missing_comment = sync.get("missing_comment")
    if missing_comment is not None:
        missing_comment = _typed(missing_comment, str, "[sync] missing_comment") or None
    if missing_comment is not None and missing != "disable":
        raise ValueError("[sync] missing_comment needs missing = 'disable'")
    return Settings(
        base_url=api.get("base_url"),
        site=api.get("site"),
        api_key_env=api.get("api_key_env", "RP_API_KEY"),
        page_size=_typed(sync.get("page_size", 100), int, "[sync] page_size"),
        journal=_typed(sync.get("journal", "rp_client.sqlite3"), str, "[sync] journal"),
        queues=None if queues is None else tuple(_typed(queues, list, "[sync] queues")),
        missing=missing,
        missing_comment=missing_comment,
        backend_class=backend.get("class"),
        backend_options=dict(_typed(backend.get("options", {}), dict, "[backend] options")),
        directory=path.parent,
    )


def _typed(value: Any, kind: type, name: str) -> Any:
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ValueError(f"{name} must be {kind.__name__}, not {value!r}")
    return value
