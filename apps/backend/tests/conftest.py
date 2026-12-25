import os
import sys

from starlette.testclient import TestClient

import api_contract

# The suite sends far more than a real client's requests per minute with one token; the per-minute API limit
# (operations.py) is tested on its own in test_operations.py with a lowered limit.
os.environ.setdefault("PROJECTBOARD_RATE_LIMIT", "1000000")

# PB-2104: tests replace session_factory per module. A module that is missed would fall back to DATABASE_URL, so an
# inherited value may never point at a real database. PostgreSQL tests name their own database in TEST_DATABASE_URL.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

# PB-2106: every request that a test makes to the API also checks the answer against the documented contract.
send_request = TestClient.request


def checked_request(self, method, url, **options):
    response = send_request(self, method, url, **options)
    api = sys.modules.get("projectboard.main")
    if api is not None and self.app is api.app:
        api_contract.check(api.app, method, response)
    return response


TestClient.request = checked_request
