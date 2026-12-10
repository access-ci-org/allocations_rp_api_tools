import pytest

from allocations_rp_client import Journal, SyncRunner
from .support import FakeRP


@pytest.fixture
def fake():
    return FakeRP()


@pytest.fixture
def rp(fake):
    with fake.client() as client:
        yield client


@pytest.fixture
def journal():
    with Journal() as journal:
        yield journal


@pytest.fixture
def runner(rp, journal):
    def build(backend, **options):
        return SyncRunner(rp, backend, journal=journal, **options)

    return build
