import pytest
from allocations_rp_api_sdk import ConflictError, ServerError, TransportError

from allocations_rp_client import Journal, Writer


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def failing(error):
    def call(key):
        calls.append(key)
        raise error

    return call


calls: list[str] = []


@pytest.fixture(autouse=True)
def reset_calls():
    calls.clear()


def api_error(cls, status):
    return cls(status=status, code="x", message="m")


def send(writer, call, **intent):
    intent.setdefault("target", (1,))
    intent.setdefault("body", {"rp_state": "disabled"})
    return writer.send("project_account_users.update", call, **intent)


def test_success_forgets_the_key_so_a_repeat_gets_a_new_one():
    journal = Journal()
    writer = Writer(journal)
    keys = []
    send(writer, lambda key: keys.append(key))
    send(writer, lambda key: keys.append(key))
    assert keys[0] != keys[1]
    assert journal.pending() == 0


@pytest.mark.parametrize("error", [TransportError("down"), api_error(ServerError, 500), api_error(ServerError, 503)])
def test_unknown_outcome_keeps_the_key_for_the_next_pass(error):
    journal = Journal()
    writer = Writer(journal)
    with pytest.raises(type(error)):
        send(writer, failing(error))
    with pytest.raises(type(error)):
        send(writer, failing(error))
    assert calls[0] == calls[1]
    assert journal.pending() == 1
    send(writer, lambda key: calls.append(key))
    assert calls[2] == calls[0]
    assert journal.pending() == 0


def test_a_refused_write_drops_its_key():
    journal = Journal()
    with pytest.raises(ConflictError):
        send(Writer(journal), failing(api_error(ConflictError, 409)))
    assert journal.pending() == 0


def test_a_different_body_or_revision_is_a_different_intent():
    journal = Journal()
    writer = Writer(journal)
    for change in ({"body": {"rp_state": "declined"}}, {"revision": "r2"}, {"target": (2,)}):
        with pytest.raises(TransportError):
            send(writer, failing(TransportError("down")))
        with pytest.raises(TransportError):
            send(writer, failing(TransportError("down")), **change)
        assert calls[-1] != calls[-2]


def test_keys_older_than_23_hours_are_replaced():
    clock = Clock()
    journal = Journal(clock=clock)
    writer = Writer(journal)
    with pytest.raises(TransportError):
        send(writer, failing(TransportError("down")))
    clock.now += 23 * 3600 + 1
    with pytest.raises(TransportError):
        send(writer, failing(TransportError("down")))
    assert calls[0] != calls[1]


def test_rows_survive_a_restart_and_old_rows_are_pruned_on_open(tmp_path):
    path = str(tmp_path / "journal.sqlite3")
    clock = Clock()
    first = Journal(path, clock=clock)
    with pytest.raises(TransportError):
        send(Writer(first), failing(TransportError("down")))
    first.close()
    second = Journal(path, clock=clock)
    assert second.pending() == 1
    send(Writer(second), lambda key: calls.append(key))
    assert calls[0] == calls[1]
    with pytest.raises(TransportError):
        send(Writer(second), failing(TransportError("down")))
    second.close()
    clock.now += 24 * 3600
    assert Journal(path, clock=clock).pending() == 0
