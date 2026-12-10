import pytest

from .conftest import BASE, KEY, envelope, reply
from rpapi_cli import config


def test_env_file_parsing(tmp_path):
    path = tmp_path / "e.env"
    path.write_text("# comment\n\nexport RP_API_URL='https://x.test'\nRP_API_SITE = PSC \nRP_API_KEY=\"k=1\"\n")
    assert config.parse_env_file(path) == {"RP_API_URL": "https://x.test", "RP_API_SITE": "PSC", "RP_API_KEY": "k=1"}


def test_env_file_overrides_environment_and_is_used_for_requests(run, api, tmp_path):
    path = tmp_path / "e.env"
    path.write_text("RP_API_URL=https://other.test\nRP_API_SITE=S2\nRP_API_KEY=file-key\n")
    route = api.get("https://other.test/v1/users").mock(return_value=reply(envelope([])))
    result = run("--env-file", path, "list", "users")
    assert result.code == 0
    headers = route.calls.last.request.headers
    assert headers["xa-api-key"] == "file-key" and headers["xa-site"] == "S2"


def test_env_file_from_environment_variable(run, api, monkeypatch, tmp_path):
    path = tmp_path / "e.env"
    path.write_text(f"RP_API_URL={BASE}\nRP_API_SITE=S3\nRP_API_KEY=k\n")
    monkeypatch.setenv("RP_API_ENV_FILE", str(path))
    api.get("/v1/users").mock(return_value=reply(envelope([])))
    assert run("list", "users").code == 0


def test_missing_settings_exit_2_and_name_the_variables(run, monkeypatch):
    for name in ("RP_API_URL", "RP_API_SITE", "RP_API_KEY"):
        monkeypatch.delenv(name)
    result = run("list", "users")
    assert result.code == 2
    assert "RP_API_URL" in result.err and "RP_API_KEY" in result.err
    assert result.out == ""


def test_unreadable_env_file_is_a_usage_error(run, tmp_path):
    result = run("--env-file", tmp_path / "missing.env", "list", "users")
    assert result.code == 2
    assert "cannot read env file" in result.err


def test_malformed_env_file_line(run, tmp_path):
    path = tmp_path / "bad.env"
    path.write_text("no equals sign\n")
    result = run("--env-file", path, "list", "users")
    assert result.code == 2
    assert "bad.env:1" in result.err


def test_key_never_printed_on_auth_failure(run, api):
    from .conftest import error_body

    api.get("/v1/users").mock(return_value=error_body("invalid_credentials", "bad key", 401))
    result = run("list", "users")
    assert result.code == 2
    assert KEY not in result.out + result.err
