"""The examples compile, the sample config loads, and the template is safe until it is filled in."""

import importlib.util
import py_compile
from pathlib import Path

import pytest

from allocations_rp_client import SyncRunner, load_settings
from .support import account, membership, merged, state_exception, unmapped_user

EXAMPLES = Path(__file__).parents[2] / "examples"


@pytest.mark.parametrize("script", sorted(EXAMPLES.glob("*.py")), ids=lambda p: p.name)
def test_every_example_compiles(script, tmp_path):
    py_compile.compile(str(script), cfile=str(tmp_path / "out.pyc"), doraise=True)


def load_template():
    spec = importlib.util.spec_from_file_location("process_queues", EXAMPLES / "process_queues.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_sample_config_loads():
    settings = load_settings(EXAMPLES / "config.toml")
    assert settings.backend_options == {}
    assert settings.page_size == 100


def test_the_unfilled_template_fails_every_item_and_acknowledges_nothing(fake, rp, journal):
    fake.put("tasks/remove_project_account_users", membership(1))
    fake.put("tasks/unmapped_users", unmapped_user(5))
    fake.put("notifications/merged_users", merged(9))
    report = SyncRunner(rp, load_template().MySite(), journal=journal).run_once()
    assert not report.ok
    assert len(report.failures) == 3
    assert fake.writes == []


def test_the_template_leaves_exceptions_and_user_states_alone(fake, rp, journal):
    fake.put("tasks/exceptions", state_exception(1))
    report = SyncRunner(rp, load_template().MySite(), journal=journal).run_once()
    assert report.ok
    assert [w for w in fake.writes if "state_exception" in w.path] == []
