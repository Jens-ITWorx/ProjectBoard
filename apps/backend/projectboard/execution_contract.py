"""Versioned, strict machine contract for Hermes -> independent executor -> reviewer.
No task text is interpreted as a shell command or as evidence of actual execution.
"""
import hashlib
import json
import os
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Sha = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
MAX_LOST_LEASES = 3
# PB-2102: infrastructure trouble is retried with backoff (about two hours in all), not forever.
MAX_TRANSIENT_ATTEMPTS = 12
PENDING_STATES = ("queued", "running")
# These say nothing about the change itself, so the same change may be requested again.
INFRASTRUCTURE_FAILURES = ("transport", "capacity", "expired")


def typed_handoff_required() -> bool:
    """PB-2102: on unless switched off explicitly: a Hermes result goes through the typed finish, with its receipt."""
    return os.getenv("HERMES_TYPED_HANDOFF_REQUIRED", "").strip().lower() not in {"0", "false", "no", "off"}


def queue_limit() -> timedelta:
    """How long a request may wait for an executor before it stops holding its card (HERMES_EXECUTION_QUEUE_HOURS)."""
    try:
        hours = float(os.getenv("HERMES_EXECUTION_QUEUE_HOURS") or 24)
    except ValueError:
        hours = 24
    return timedelta(hours=hours if 0 < hours <= 720 else 24)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExecutionSpec(StrictModel):
    request_id: UUID
    mode: Literal["implementation", "existing_patch"]
    repository: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", max_length=500)]
    instance: Annotated[str, Field(min_length=8, max_length=500)]
    base_sha: Sha
    source_sha: Sha | None = None
    patch: str = Field(default="", max_length=200000)
    note: str = Field(default="", max_length=10000)

    @model_validator(mode="after")
    def check_mode(self):
        if self.mode == "implementation":
            if self.source_sha is not None or not self.patch.startswith("diff --git "):
                raise ValueError("Implementation requires a concrete unified Git diff, not an existing source commit")
        elif self.source_sha is None or self.patch:
            raise ValueError("Existing-patch validation requires an exact source SHA and no new diff")
        return self


class ClaimSpec(StrictModel):
    token: UUID
    seconds: int = Field(default=900, ge=60, le=1800)
    policy_revision: int = Field(strict=True, ge=0)


class CheckReceipt(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    exit_code: int = Field(strict=True, ge=0, le=0)
    stdout_sha256: Digest
    stderr_sha256: Digest
    duration_ms: int = Field(strict=True, ge=0)


class ExecutionReceipt(StrictModel):
    token: UUID
    scope_digest: Digest
    candidate_sha: Sha
    disposition: Literal["candidate", "already_present"]
    branch: str | None = Field(default=None, max_length=100)
    checks: list[CheckReceipt] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def check_receipt(self):
        if len({check.name for check in self.checks}) != len(self.checks):
            raise ValueError("Duplicate check")
        if (self.disposition == "candidate") != bool(self.branch):
            raise ValueError("Candidate results require their private branch; already-present results do not")
        return self


class FailureSpec(StrictModel):
    token: UUID
    category: Literal["transport", "capacity", "test_failed", "test_timeout", "patch_conflict", "policy", "stale"]
    detail: str = Field(min_length=1, max_length=1000)


class WithdrawSpec(StrictModel):
    reason: str = Field(min_length=1, max_length=2000)


class LaneDecision(StrictModel):
    paused: StrictBool
    reason: str = Field(default="", max_length=500)
    revision: int | None = Field(default=None, strict=True, ge=0)


class FinishSpec(StrictModel):
    token: UUID
    outcome: Literal["analysis", "review"]
    note: str = Field(min_length=1, max_length=10000)
    job_id: UUID | None = None
    candidate_sha: Sha | None = None
    recommendation: Literal["merge_recommended", "already_present", "changes_required", "review_ready"] | None = None

    @model_validator(mode="after")
    def check_outcome(self):
        review = (self.job_id, self.candidate_sha, self.recommendation)
        if self.outcome == "analysis" and any(item is not None for item in review):
            raise ValueError("Analysis cannot claim a code execution receipt")
        if self.outcome == "review" and any(item is None for item in review):
            raise ValueError("Code review requires a validated execution job, exact candidate and recommendation")
        if not self.note.strip():
            raise ValueError("A result is required")
        return self


def scope_digest(project_id, task_id, snapshot, spec: ExecutionSpec):
    body = {"project_id": str(project_id), "task_id": str(task_id), "snapshot": snapshot,
            "spec": spec.model_dump(mode="json")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def claim_branch(job_id: UUID, attempt: int):
    return f"dot/hermes-exec-{job_id.hex}-{attempt}"


def failure_state(transient: bool, attempt: int):
    # Infrastructure unavailability is not a failed change: back off and try again, a bounded number of times.
    return "queued" if transient and attempt < MAX_TRANSIENT_ATTEMPTS else "failed"


def retry_delay(attempt: int):
    return min(900, 60 * 2 ** max(0, min(attempt-1, 4)))


class WorkTypeItem(StrictModel):
    task_id: UUID
    mode: Literal["analysis", "implementation", "existing_patch"]


class WorkTypeBatch(StrictModel):
    items: list[WorkTypeItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_tasks(self):
        if len({item.task_id for item in self.items}) != len(self.items):
            raise ValueError("Duplicate task work type")
        return self
