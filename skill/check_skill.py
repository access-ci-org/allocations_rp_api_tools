"""Check the skill against the code it describes.

Run from the repository root, where uv has both the CLI and the SDK:

    uv run python skill/check_skill.py

It fails when the skill names an rpapi command the parser rejects, an SDK
method the client lacks, a client example or outcome that is gone, or a
relative link to a file that does not exist.

The example and outcome checks read examples/ and
src/allocations_rp_client/outcomes.py in this repository.
"""

import contextlib
import io
import re
import shlex
import sys
from pathlib import Path

from allocations_rp_api_sdk import Client
from rpapi_cli.cli import build_parser

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / "allocations-rp-api"

FENCE = re.compile(r"```[a-z]*\n(.*?)```", re.S)
SDK_CALL = re.compile(r"\brp\.([a-z_]+(?:\.[a-z_]+)*)\(")
LINK = re.compile(r"\]\(([^)#]+)\)")
EXAMPLE = re.compile(r"`(?:examples/)?([a-z_]+\.(?:py|toml))`")
OUTCOME = re.compile(r"`(Done|PersonMapped|ProjectMapped|Provisioned|Hold|InProgress|Decline|Skip)\(")


def main() -> int:
    problems: list[str] = []
    parser = build_parser()
    rp = Client(base_url="https://example.org", site="check", api_key="check")
    repo = ROOT.parent
    outcomes = (repo / "src/allocations_rp_client/outcomes.py").read_text()
    commands = calls = 0

    frontmatter = (SKILL / "SKILL.md").read_text().split("---")[1]
    for key in ("name:", "description:"):
        if key not in frontmatter:
            problems.append(f"SKILL.md: frontmatter lacks {key}")

    for path in sorted(SKILL.rglob("*.md")):
        text = path.read_text()
        where = path.relative_to(ROOT)

        for block in FENCE.findall(text):
            for line in block.splitlines():
                if not line.startswith("rpapi "):
                    continue
                commands += 1
                argv = shlex.split(line.split(" > ")[0].split(" || ")[0])[1:]
                err = io.StringIO()
                try:
                    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                        parser.parse_args(argv)
                except SystemExit as stop:
                    if stop.code:  # --help exits 0
                        reason = err.getvalue().strip().splitlines()[-1]
                        problems.append(f"{where}: `{line}`: {reason}")

        for dotted in set(SDK_CALL.findall(text)):
            calls += 1
            target = rp
            try:
                for part in dotted.split("."):
                    target = getattr(target, part)
            except AttributeError:
                problems.append(f"{where}: rp.{dotted} is not in the SDK")

        for link in LINK.findall(text):
            if not link.startswith(("http", "<")) and not (path.parent / link).exists():
                problems.append(f"{where}: link to missing file {link}")

        for name in set(EXAMPLE.findall(text)):
            if name == "backend.py":
                continue
            if not (repo / "examples" / name).exists():
                problems.append(f"{where}: client example {name} does not exist")

        for name in set(OUTCOME.findall(text)):
            if f"class {name}" not in outcomes:
                problems.append(f"{where}: outcome {name} is not in outcomes.py")

    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"checked {commands} rpapi commands and {calls} SDK methods: {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
