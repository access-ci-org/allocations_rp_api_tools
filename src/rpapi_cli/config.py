import os
import sys
from pathlib import Path
from typing import Mapping, Optional

from allocations_rp_api_sdk import Client, ConfigurationError

from . import output

ENV_FILE_VAR = "RP_API_ENV_FILE"
SETTINGS_VARS = ("RP_API_URL", "RP_API_SITE", "RP_API_KEY")


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        name, sep, value = line.partition("=")
        if not sep or not name.strip():
            raise ConfigurationError(f"{path}:{number}: expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def resolve_env_file(explicit: Optional[str], environ: Mapping[str, str] = os.environ) -> Optional[Path]:
    chosen = explicit or environ.get(ENV_FILE_VAR)
    return Path(chosen).expanduser() if chosen else None


def load_settings(env_file: Optional[Path], environ: Mapping[str, str] = os.environ) -> dict[str, Optional[str]]:
    """Process environment first, overridden by values in the env file when one is named."""
    from_file: dict[str, str] = {}
    if env_file is not None:
        try:
            from_file = parse_env_file(env_file)
        except OSError as error:
            raise ConfigurationError(f"cannot read env file {env_file}: {error.strerror}") from error
    return {name: from_file.get(name) or environ.get(name) for name in SETTINGS_VARS}


def make_client(env_file: Optional[str], timeout: float) -> Client:
    settings = load_settings(resolve_env_file(env_file))
    return Client(
        base_url=settings["RP_API_URL"],
        site=settings["RP_API_SITE"],
        api_key=settings["RP_API_KEY"],
        timeout=timeout,
    )


class UsageError(Exception):
    """The command line is wrong in a way argparse cannot see; exit status 2."""


class Context:
    """What a command needs: a lazily built client, output options and the stderr channel."""

    def __init__(self, env_file: Optional[str], fmt: str, fields: Optional[list[str]], timeout: float) -> None:
        self.env_file = env_file
        self.fmt = fmt
        self.fields = fields
        self.timeout = timeout
        self._client: Optional[Client] = None

    @property
    def client(self) -> Client:
        if self._client is None:
            self._client = make_client(self.env_file, self.timeout)
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def emit(self, records, columns=None, **options) -> int:
        return output.emit(records, self.fmt, self.fields, columns, **options)

    @staticmethod
    def note(message: str) -> None:
        print(message, file=sys.stderr)
