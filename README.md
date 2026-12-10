# Allocations RP API tools

Tools for Resource Providers that use the ACCESS Allocations RP API. All three are built on the [Python SDK](https://github.com/access-ci-org/allocations_rp_api_sdk).

| Tool | What it is for | Docs |
| --- | --- | --- |
| `rpapi` | A command for the people who run a site: see what is waiting, look up a person or a project, answer one task, acknowledge one notification, set resource user states, export reports. | [docs/cli.md](docs/cli.md) |
| `allocations_rp_client` | A library and a template for the scheduled job that works every task and notification queue. You copy one file and fill in your site's own work. | [docs/client.md](docs/client.md) |
| Agent skill | Teaches a coding agent to use `rpapi`, the client and the SDK. | [skill/allocations-rp-api/](skill/allocations-rp-api/SKILL.md) |

These tools are in beta. Commands, options, the client's interface and the skill can change between versions without notice. Install from a tag or a commit if you need a fixed version.

## Install

You need Python 3.11 or newer. One package, `allocations-rp-api-tools`, holds both the `rpapi` command and the `allocations_rp_client` library. Its only runtime dependency is the SDK, `access-allocations-rp-api-sdk`, which is installed from PyPI. The package itself is not on PyPI, so install it from this repository.

To put `rpapi` on your PATH with [uv](https://docs.astral.sh/uv/) or pipx:

```
uv tool install git+https://github.com/access-ci-org/allocations_rp_api_tools
pipx install git+https://github.com/access-ci-org/allocations_rp_api_tools
rpapi --help
```

To use the client library in your own project:

```
uv add git+https://github.com/access-ci-org/allocations_rp_api_tools
pip install git+https://github.com/access-ci-org/allocations_rp_api_tools
```

The client's template and example scripts are in [`examples/`](examples/). Clone the repository to get them:

```
git clone https://github.com/access-ci-org/allocations_rp_api_tools.git
```

## Agent skill

`skill/allocations-rp-api/` is the skill. To use it with Claude Code, copy that directory from a clone into `~/.claude/skills/`:

```
git clone https://github.com/access-ci-org/allocations_rp_api_tools.git
cp -r allocations_rp_api_tools/skill/allocations-rp-api ~/.claude/skills/
```

The skill expects `rpapi` to be installed, as above.

## Configure

Both tools read the same three values as the API and the SDK: `RP_API_URL`, `RP_API_SITE` and `RP_API_KEY`. [docs/cli.md](docs/cli.md) and [docs/client.md](docs/client.md) say where each tool reads them from.

## Work on the code

```
git clone https://github.com/access-ci-org/allocations_rp_api_tools.git
cd allocations_rp_api_tools
uv sync
uv run rpapi --help
uv run pytest
uv run python skill/check_skill.py
```

| Path | Holds |
| --- | --- |
| `src/rpapi_cli/` | the `rpapi` command |
| `src/allocations_rp_client/` | the client library |
| `examples/` | the client template, its config, and a script for each by-hand job |
| `skill/` | the agent skill and `check_skill.py` |
| `tests/cli/`, `tests/client/` | the tests for each |
| `docs/` | the guide for each tool, and the client's design notes |

`skill/check_skill.py` checks the skill against the code. It fails when the skill names an `rpapi` command the parser rejects, an SDK method that does not exist, a client example or outcome that is gone, or a link to a missing file.

`tests/client/integration/` is opt-in and needs a sandbox deployment. See [docs/client.md](docs/client.md#tests).

## License

Apache License 2.0. See [LICENSE](LICENSE).
