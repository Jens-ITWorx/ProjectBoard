"""The execution protocol is typed and cannot convert proposals into successful test receipts."""
import os
import unittest
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from projectboard.execution_contract import (ExecutionSpec, ExecutionReceipt, FinishSpec, MAX_TRANSIENT_ATTEMPTS, claim_branch,
                                               failure_state, queue_limit, retry_delay, scope_digest, typed_handoff_required)

SHA = "a" * 40
HASH = "c" * 64

def spec(**changes):
    return {"request_id": str(uuid4()), "mode": "implementation", "repository": "Jens/Example",
            "instance": "https://git.example.test", "base_sha": SHA, "patch": "diff --git a/x b/x\n",
            **changes}

def receipt(**changes):
    return {"token": str(uuid4()), "scope_digest": HASH, "candidate_sha": SHA,
            "disposition": "candidate", "branch": "dot/hermes-exec-fixture-1",
            "checks": [{"name": "regression", "exit_code": 0, "stdout_sha256": HASH,
                        "stderr_sha256": HASH, "duration_ms": 12}], **changes}

class ContractTests(unittest.TestCase):
    def test_build_requires_patch_and_rejects_source(self):
        for changes in ({"patch": ""}, {"source_sha": SHA}, {"base_sha": "main"}, {"command": "ls"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ExecutionSpec.model_validate(spec(**changes))
    def test_existing_patch_requires_exact_source_and_no_rebuild(self):
        valid = spec(mode="existing_patch", source_sha=SHA, patch="")
        self.assertEqual(ExecutionSpec.model_validate(valid).source_sha, SHA)
        for changes in ({"source_sha": None}, {"patch": "diff --git a/a b/a\n"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ExecutionSpec.model_validate({**valid, **changes})
    def test_receipt_requires_actual_successful_unique_checks(self):
        for changes in ({"checks": []}, {"checks": [{**receipt()["checks"][0], "exit_code": 1}]},
                        {"checks": [receipt()["checks"][0]] * 2}, {"candidate_sha": "main"},
                        {"tests_passed": True}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ExecutionReceipt.model_validate(receipt(**changes))
    def test_review_requires_receipt_and_candidate_not_prose(self):
        with self.assertRaises(ValidationError):
            FinishSpec.model_validate({"token": str(uuid4()), "outcome": "review", "note": "Tests passed"})
        with self.assertRaises(ValidationError):
            FinishSpec.model_validate({"token": str(uuid4()), "outcome": "analysis", "note": "Analysis",
                                       "job_id": str(uuid4()), "candidate_sha": SHA})
        self.assertEqual(FinishSpec.model_validate({"token": str(uuid4()), "outcome": "analysis",
                                                   "note": "Architecture analysis"}).outcome, "analysis")
    def test_scope_and_retry_are_deterministic(self):
        request = ExecutionSpec.model_validate(spec())
        first = scope_digest("p", "t", HASH, request)
        self.assertNotEqual(first, scope_digest("p", "different", HASH, request))
        self.assertEqual(first, scope_digest("p", "t", HASH, request))
        self.assertNotEqual(first, scope_digest("p", "t", "d" * 64, request))
        job = uuid4()
        self.assertEqual(claim_branch(job, 2), f"dot/hermes-exec-{job.hex}-2")
        self.assertEqual(failure_state(True, 1), "queued")
        self.assertEqual(failure_state(True, MAX_TRANSIENT_ATTEMPTS - 1), "queued")
        self.assertEqual(failure_state(True, MAX_TRANSIENT_ATTEMPTS), "failed")
        self.assertEqual(retry_delay(1), 60)
        self.assertEqual(retry_delay(30), 900)
        self.assertEqual(failure_state(False, 1), "failed")
    def test_strict_handoff_is_on_unless_switched_off(self):
        for value, expected in (("", True), ("true", True), ("anything", True), ("0", False), (" False ", False), ("off", False)):
            with self.subTest(value=value), patch.dict(os.environ, {"HERMES_TYPED_HANDOFF_REQUIRED": value}):
                self.assertIs(typed_handoff_required(), expected)
    def test_queue_limit_falls_back_on_nonsense(self):
        for value, hours in (("", 24), ("6", 6), ("0.5", 0.5), ("0", 24), ("-3", 24), ("nan", 24), ("soon", 24), ("99999", 24)):
            with self.subTest(value=value), patch.dict(os.environ, {"HERMES_EXECUTION_QUEUE_HOURS": value}):
                self.assertEqual(queue_limit(), timedelta(hours=hours))
