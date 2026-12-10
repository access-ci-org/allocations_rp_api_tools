import os

import allocations_rp_api_sdk as rp
import pytest

REQUIRED = ("RP_API_URL", "RP_API_SITE", "RP_API_KEY")


def pytest_collection_modifyitems(config, items):
    skip = None
    if os.environ.get("RP_API_INTEGRATION") != "1":
        skip = "set RP_API_INTEGRATION=1 to run integration tests"
    else:
        missing = [name for name in REQUIRED if not os.environ.get(name)]
        if missing:
            skip = f"integration tests need {', '.join(missing)}"
    if skip:
        marker = pytest.mark.skip(reason=skip)
        for item in items:
            if "integration" in str(item.fspath):
                item.add_marker(marker)


@pytest.fixture(scope="session")
def client():
    with rp.Client() as client:
        yield client
