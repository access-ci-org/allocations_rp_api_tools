import pytest

from allocations_rp_client import SiteBackend, SiteStatus, load_settings, site_status
from .support import membership, merged

BACKEND = '''
from allocations_rp_client import Done, SiteBackend

class Demo(SiteBackend):
    def __init__(self, label="x"):
        self.label = label
        self.seen = []

    def merge_people(self, notification):
        self.seen.append(notification.merged_user_id)
        return Done()
'''


def write_config(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    return path


def test_every_key_is_read(tmp_path):
    path = write_config(
        tmp_path,
        """
[api]
base_url = "https://rp.example"
site = "mysite"
api_key_env = "MY_KEY"
[sync]
page_size = 50
journal = "j.sqlite3"
queues = ["tasks.unmapped_users"]
missing = "disable"
missing_comment = "left"
[backend]
class = "demo:Demo"
options = { label = "a" }
""",
    )
    settings = load_settings(path)
    assert (settings.base_url, settings.site, settings.api_key_env) == ("https://rp.example", "mysite", "MY_KEY")
    assert (settings.page_size, settings.queues, settings.missing, settings.missing_comment) == (
        50, ("tasks.unmapped_users",), "disable", "left")
    assert settings.journal_path() == str(tmp_path / "j.sqlite3")
    assert settings.backend_options == {"label": "a"}


def test_defaults_when_the_file_is_nearly_empty(tmp_path):
    settings = load_settings(write_config(tmp_path, ""))
    assert (settings.page_size, settings.queues, settings.missing, settings.api_key_env) == (100, None, None, "RP_API_KEY")



def test_empty_missing_comment_is_unset(tmp_path):
    settings = load_settings(write_config(tmp_path, "[sync]\nmissing = 'disable'\nmissing_comment = ''"))
    assert settings.missing_comment is None


@pytest.mark.parametrize(
    "text, message",
    [
        ("[apy]\nsite = 'x'", "unknown section"),
        ("[sync]\npage_siz = 5", "unknown keys"),
        ("[sync]\npage_size = 'big'", "page_size must be int"),
        ("[sync]\nclear_missing = true", "unknown keys in \\[sync\\].*clear_missing"),
        ("[sync]\nmissing = 'delete'", "missing must be 'clear' or 'disable'"),
        ("[sync]\nmissing_comment = 'left'", "missing_comment needs missing = 'disable'"),
        ("[sync]\nmissing = 'clear'\nmissing_comment = 'left'", "missing_comment needs missing = 'disable'"),
        ("[sync]\nmissing = 'disable'\nmissing_comment = 5", "missing_comment must be str"),
    ],
)
def test_a_typo_or_wrong_type_is_an_error(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_settings(write_config(tmp_path, text))


def test_the_api_key_comes_from_the_named_variable(tmp_path, monkeypatch):
    settings = load_settings(write_config(tmp_path, '[api]\nbase_url = "https://rp.test"\nsite = "s"\napi_key_env = "MY_KEY"'))
    monkeypatch.delenv("MY_KEY", raising=False)
    with pytest.raises(ValueError, match="MY_KEY"):
        settings.client()
    monkeypatch.setenv("MY_KEY", "secret")
    settings.client().close()


def test_settings_build_a_backend_and_a_runner_that_works(tmp_path, fake):
    (tmp_path / "demo.py").write_text(BACKEND)
    path = write_config(
        tmp_path,
        '[sync]\njournal = ":memory:"\n[backend]\nclass = "demo:Demo"\noptions = { label = "a" }',
    )
    settings = load_settings(path)
    backend = settings.backend()
    assert isinstance(backend, SiteBackend) and backend.label == "a"
    fake.put("notifications/merged_users", merged(3))
    with fake.client() as rp:
        report = settings.runner(rp, backend).run_once()
    assert backend.seen == [3]
    assert report.handled == 1


def test_a_backend_class_is_required_to_build_one(tmp_path):
    with pytest.raises(ValueError, match="class"):
        load_settings(write_config(tmp_path, "")).backend()
    with pytest.raises(ValueError, match="module:Name"):
        load_settings(write_config(tmp_path, '[backend]\nclass = "demo"')).backend()


def test_status_lists_what_is_waiting(fake, rp):
    fake.put("tasks/remove_project_account_users", membership(1), membership(2))
    fake.put("notifications/merged_users", merged(1))
    status = site_status(rp)
    assert isinstance(status, SiteStatus)
    assert status.me.site_name == "site-1"
    assert status.pending == 3
    assert "remove_project_account_users: 2" in status.summary()
    assert fake.writes == []


def test_status_says_when_nothing_waits(rp):
    assert "nothing waiting" in site_status(rp).summary()
