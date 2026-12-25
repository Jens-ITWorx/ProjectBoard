"""PB-2106: what every endpoint answers, in one place.

`returns(Model)` only documents a response. FastAPI does not filter, convert or refuse anything because of it, so a
mistake here can never drop a field or turn a working answer into a 500 in production. The tests keep it true instead:
the test client checks every successful answer against its model, unknown fields included (tests/conftest.py), and
tests/test_api_contract.py fails for an endpoint without a schema. Change a route's answer and its model together.

This module imports no routes, so every route module can use it.
"""
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from .worker_inputs import Priority, ProjectStatus, TaskStatus

WorkType = Literal["analysis", "implementation", "existing_patch"]
Lane = Literal["standard", "complex"]


def returns(model: Any, status: int = 200) -> dict[int | str, dict[str, Any]]:
    """For a route's `responses`: document what it answers with this status, without validating it at run time."""
    return {status: {"model": model}}


def _without_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


def left_out() -> Any:
    """A field that is only sent in some cases. Its type says what it holds when it is there, so it accepts null only if
    the type does; the generated TypeScript gets `field?:`."""
    return Field(default=None, json_schema_extra=_without_default)


# Shared parts

class CreatedId(BaseModel):
    id: UUID


class TaskLink(BaseModel):
    id: UUID
    key: str
    title: str


class LinkedTask(BaseModel):
    id: UUID
    key: str
    title: str
    status: TaskStatus


class ChecklistOut(BaseModel):
    id: UUID
    title: str
    done: bool


class ProjectOut(BaseModel):
    id: UUID
    workspace_id: UUID
    key: str
    name: str
    description: str
    status: ProjectStatus


class TaskOut(BaseModel):
    historical_done: bool = False
    id: UUID
    project_id: UUID
    key: str
    title: str
    description: str
    status: TaskStatus
    priority: Priority
    board_position: int|None = None


class TaskBrief(BaseModel):
    """A task without its description, which can be 20,000 characters."""
    id: UUID
    project_id: UUID
    key: str
    title: str
    status: TaskStatus
    priority: Priority
    board_position: int | None


class TaskFull(TaskBrief):
    description: str


# Health, people and workspaces

class HealthOut(BaseModel):
    status: Literal["ok", "unavailable"]


class Me(BaseModel):
    subject: str


class ProfileOut(BaseModel):
    subject: str
    display_name: str | None


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    role: str


class MemberRole(BaseModel):
    subject: str
    role: str


class SummaryOut(BaseModel):
    active_projects: int
    # Statuses without tasks are left out.
    tasks_by_status: dict[TaskStatus, int]
    explicit_blockers: int


class ShortcutOut(BaseModel):
    id: UUID
    title: str
    project_id: UUID
    key: str


class SearchHit(BaseModel):
    """One result of the search within a workspace. A repository belongs to no project; evidence names its task."""
    kind: Literal["project", "task", "repository", "evidence"]
    id: UUID
    project_id: UUID | None
    title: str
    task_id: UUID = left_out()
    # Only on a task whose key was typed.
    exact: Literal[True] = left_out()


class GlobalSearchHit(BaseModel):
    type: Literal["project", "task"]
    id: UUID
    project_id: UUID
    workspace_id: UUID
    key: str
    title: str
    status: TaskStatus | ProjectStatus


class GlobalSearchOut(BaseModel):
    results: list[GlobalSearchHit]


# Activity and notifications

class ActorOut(BaseModel):
    subject: str
    name: str
    kind: Literal["member", "agent", "unknown"]


class ActivityTask(TaskLink):
    # False for a deleted task: key and title then come from the last snapshot.
    exists: bool


class ActivityDetail(BaseModel):
    decision: str | None = left_out()
    action: str | None = left_out()
    kind: str | None = left_out()


class FieldChange(BaseModel):
    """A changed field; only short fields carry the old and new value."""
    field: str
    from_: str | bool | None = Field(default=None, alias="from", json_schema_extra=_without_default)
    to: str | bool | None = left_out()


class ActivityBase(BaseModel):
    seq: int
    # Every change merged into this entry.
    seqs: list[int]
    entity: str
    operation: Literal["insert", "update", "delete"]
    recorded_at: datetime | None
    actor: ActorOut | None
    task: ActivityTask | None
    label: str | None
    detail: ActivityDetail
    changes: list[FieldChange]
    quiet: bool


class ActivityEntry(ActivityBase):
    unread: bool


class ActivityPage(BaseModel):
    events: list[ActivityEntry]
    next: int | None


class WorkspaceNotification(ActivityBase):
    project_id: UUID
    project: str
    # Merged entries only; everything in this list is unread.
    unread: bool = left_out()


class WorkspaceNotifications(BaseModel):
    events: list[WorkspaceNotification]
    next: int | None


class UnreadItem(BaseModel):
    seq: int
    seqs: list[int]
    entity: str
    operation: Literal["insert", "update", "delete"]


class UnreadOut(BaseModel):
    unread: int
    more: bool
    events: list[UnreadItem]


class SeenOut(BaseModel):
    seen_seq: int


class ReadOut(BaseModel):
    read: Literal[True]


class ReadCount(BaseModel):
    read: int


class UpdatedCount(BaseModel):
    updated: int


# Tasks and the board

class BoardColumn(BaseModel):
    status: TaskStatus
    task_ids: list[UUID]


class MovedOut(BaseModel):
    moved: bool


class RelationsOut(BaseModel):
    parent_id: UUID | None
    blocker: str | None
    prerequisites: list[UUID]


class FeaturesOut(BaseModel):
    """How much of each optional area this project uses."""
    repositories: int
    agents: int
    integrations: int


class DependencyRow(BaseModel):
    task: TaskLink
    parent: TaskLink | None
    prerequisites: list[TaskLink]
    blocker: str | None


class DependencyPage(BaseModel):
    tasks: list[DependencyRow]
    has_more: bool


# Planning

class PlanOut(BaseModel):
    assignee: str | None
    due_date: date | None
    milestone_id: UUID | None


class MilestoneOut(BaseModel):
    id: UUID
    name: str
    due_date: date | None


class WaitingOn(TaskLink):
    milestone_id: UUID | None


class RoadmapItem(BaseModel):
    id: UUID
    title: str
    status: TaskStatus
    waiting_on: list[WaitingOn]


class RoadmapMilestone(MilestoneOut):
    tasks: list[RoadmapItem]


class OpenPrerequisite(BaseModel):
    id: UUID
    number: int


class PlannedBase(TaskBrief):
    project: str
    assignee: str | None
    due_date: date | None
    milestone_id: UUID | None
    blocked: bool
    # Only on an imported task that is done without its required verification.
    historical_done: Literal[True] = left_out()
    # Only on a blocked task: the open prerequisites and the written reason.
    waiting: list[OpenPrerequisite] = left_out()
    reason: str | None = left_out()


class PlannedTask(PlannedBase):
    description: str


class PlanningPage(BaseModel):
    tasks: list[PlannedTask]
    has_more: bool
    next_offset: int | None


class PlannedCard(PlannedBase):
    checklist_done: int
    checklist_total: int
    comments: int


class PlannedCardPage(BaseModel):
    """The same list with `compact` or `brief`: what a board card shows, without descriptions."""
    tasks: list[PlannedCard]
    has_more: bool
    next_offset: int | None


class SavedViewFilters(BaseModel):
    name: str
    mode: Literal["inbox", "mine", "focus", "all"]
    status: TaskStatus | None


class StoredView(SavedViewFilters):
    project: UUID | None
    only: Literal["open", "blocked", "overdue"] | None


class SavedViewOut(SavedViewFilters):
    id: UUID
    # Views saved before these filters existed do not have them.
    project: UUID | None = left_out()
    only: Literal["open", "blocked", "overdue"] | None = left_out()


class TemplateTask(BaseModel):
    title: str
    description: str
    priority: Priority


class TemplateOut(BaseModel):
    id: UUID
    name: str
    tasks: list[TemplateTask]


class ScheduleOut(BaseModel):
    id: UUID
    template_id: UUID
    interval_days: int
    next_due: date


class CountOut(BaseModel):
    count: int


class CompletedTask(BaseModel):
    id: UUID
    project_id: UUID
    title: str


class StatusCounts(BaseModel):
    inbox: int
    backlog: int
    ready: int
    in_progress: int
    verification: int
    done: int
    cancelled: int


class NextMilestone(BaseModel):
    name: str
    due_date: date | None


class PortfolioProject(BaseModel):
    id: UUID
    name: str
    status: ProjectStatus
    # Every task that is not cancelled.
    total: int
    done: int
    overdue: int
    blocked: int
    flow: StatusCounts
    milestone: NextMilestone | None
    last_activity: datetime | None


class ThroughputWeek(BaseModel):
    start: date
    completed: int
    mean_hours: float | None


# Import and export

class ImportItem(BaseModel):
    source_id: str
    title: str


class ImportPreview(BaseModel):
    new: int
    duplicates: int
    tasks: list[ImportItem]


class ImportResult(BaseModel):
    created: int
    duplicates: int


class ProjectExport(BaseModel):
    """The archive of a project. Each section holds the stored rows of that kind (project_export.export_sections lists
    their columns); a reader checks `format` and `schema_version` first."""
    format: Literal["projectboard-project"]
    schema_version: Literal[1]
    project: ProjectOut
    tasks: list[dict[str, Any]]
    checklist: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    milestones: list[dict[str, Any]]
    task_plans: list[dict[str, Any]]
    recurring_schedules: list[dict[str, Any]]
    templates: list[dict[str, Any]]
    criteria: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    reviews: list[dict[str, Any]]
    repositories: list[dict[str, Any]]
    repository_activity: list[dict[str, Any]]
    webhook_deliveries: list[dict[str, Any]]
    agents: list[dict[str, Any]]
    agent_events: list[dict[str, Any]]
    leases: list[dict[str, Any]]
    integrations: list[dict[str, Any]]
    integration_events: list[dict[str, Any]]
    integration_syncs: list[dict[str, Any]]
    activity: list[dict[str, Any]]


# Repositories and issue sync

class RepositoryOut(BaseModel):
    id: UUID
    provider: str
    full_name: str
    default_branch: str
    private: bool
    synced_at: datetime | None
    last_error: str | None
    last_error_status: int | None
    sync_failures: int
    next_sync_at: datetime | None


class RepositorySync(BaseModel):
    processed: int
    next_page: int | None


class CommitOut(BaseModel):
    sha: str
    message: str


class RepositoryActivityOut(BaseModel):
    repository_id: UUID
    kind: str
    external_id: str
    title: str
    state: str
    # Tasks of this project whose key is in the title.
    task_ids: list[UUID]


class IssueSyncOff(BaseModel):
    enabled: Literal[False]


class IssueSyncError(BaseModel):
    key: str
    error: str | None


class IssueSyncOn(BaseModel):
    enabled: Literal[True]
    repository_id: UUID
    repository: str | None
    enabled_at: datetime
    synced_at: datetime | None
    last_error: str | None
    # Linked tasks per state (creating, linked, error); states without tasks are left out.
    links: dict[str, int]
    # Only when reading, not in the answer to switching it on.
    errors: list[IssueSyncError] = left_out()


# Integrations

class AcceptedOut(BaseModel):
    accepted: Literal[True]


class EventAccepted(AcceptedOut):
    duplicate: bool


class IntegrationOut(BaseModel):
    id: UUID
    source: str
    enabled: bool


class EventPayload(BaseModel):
    external_id: str
    kind: str
    title: str
    summary: str
    reference: str
    # Once the proposal became a task.
    accepted_task_id: UUID = left_out()
    accepted_by: str = left_out()


class IntegrationEventOut(BaseModel):
    id: UUID
    source: str
    kind: str
    payload: EventPayload
    state: str
    attempts: int
    received_at: datetime
    error: str | None
    accepted_task: TaskLink | None


class IntegrationEventPage(BaseModel):
    events: list[IntegrationEventOut]
    has_more: bool
    next_offset: int | None


class EventState(BaseModel):
    id: UUID
    state: str


class SyncAccepted(BaseModel):
    accepted: int


class LastSync(BaseModel):
    state: str
    finished_at: datetime
    accepted: int


class IntegrationHealth(IntegrationOut):
    native_configured: bool
    signed_ingestion_configured: bool
    state: Literal["disabled", "needs_configuration", "attention", "observed", "waiting"]
    overdue: bool
    # Events per state; states without events are left out.
    counts: dict[str, int]
    last_received: datetime | None
    last_sync: LastSync | None


class SyncRunOut(BaseModel):
    id: UUID
    source: str
    started_at: datetime
    finished_at: datetime
    state: str
    accepted: int


class SyncHistory(BaseModel):
    runs: list[SyncRunOut]
    has_more: bool


# Verification

class ProviderCheck(BaseModel):
    """What the Git provider confirmed about a commit; a CI check also names the contexts it looked at."""
    sha: str
    kind: Literal["commit", "ci"]
    required_contexts: list[str] = left_out()
    contexts: dict[str, str] = left_out()


class Attestation(ProviderCheck):
    provider: str
    repository_id: UUID
    verified_at: datetime


class ReviewOut(BaseModel):
    id: UUID
    decision: Literal["approved", "rejected"]
    reviewer: str
    note: str
    created_at: datetime
    self_review: bool


class EvidenceOut(BaseModel):
    id: UUID
    kind: str
    reference: str
    attestation: Attestation | None
    submitted_by: str
    # The latest review decides.
    decision: Literal["approved", "rejected", "pending"]
    self_reviewed: bool
    reviews: list[ReviewOut]


class CriterionOut(BaseModel):
    id: UUID
    description: str
    required: bool
    passed: bool
    evidence: list[EvidenceOut]


class ViewerOut(BaseModel):
    """What the caller may do with this task's verification."""
    subject: str
    role: str
    can_submit: bool
    can_review: bool
    can_manage: bool
    solo: bool
    reviewers: list[str]


class ExecutionCheck(BaseModel):
    name: str
    exit_code: int
    stdout_sha256: str
    stderr_sha256: str
    duration_ms: int


class ExecutionEvidence(BaseModel):
    commit: ProviderCheck
    ci: ProviderCheck | None


class ExecutionResult(BaseModel):
    """The receipt of a validated execution."""
    scope_digest: str
    candidate_sha: str
    disposition: Literal["candidate", "already_present"]
    branch: str | None
    checks: list[ExecutionCheck]
    provider_verified: ExecutionEvidence
    executor_id: UUID
    attempt: int
    recorded_at: datetime
    policy_revision: int | None


class ExecutionOut(BaseModel):
    id: UUID
    project_id: UUID
    task_id: UUID
    repository_id: UUID
    mode: Literal["implementation", "existing_patch"]
    repository: str
    instance: str
    base_sha: str
    source_sha: str | None
    state: Literal["queued", "running", "validated", "failed", "stale", "withdrawn"]
    attempts: int
    lost_leases: int
    retry_after: datetime | None
    lane: Lane
    policy_revision: int | None
    scope_digest: str
    receipt: ExecutionResult | None
    failure_category: str | None
    failure_detail: str | None
    review_decision: str | None
    reviewed_at: datetime | None
    self_review: bool | None
    created_at: datetime
    updated_at: datetime
    lease_expires_at: datetime | None


class WorkerLaneOut(BaseModel):
    lane: Lane
    paused: bool
    reason: str
    # The dashboard's policy revision, when it sent one.
    revision: int | None
    # null as long as nobody decided anything about this lane.
    updated_by: str | None
    updated_at: datetime | None


class WorkerLanes(BaseModel):
    lanes: list[WorkerLaneOut]


class VerificationOut(BaseModel):
    passed: bool
    criteria: list[CriterionOut]
    viewer: ViewerOut
    work_type: WorkType | None
    classification_pending: bool
    # Only for a task with a current execution.
    execution: ExecutionOut = left_out()


class ReportTask(BaseModel):
    id: UUID
    title: str
    status: TaskStatus
    passed: bool
    criteria: list[CriterionOut]


class VerificationReport(BaseModel):
    tasks: list[ReportTask]
    has_more: bool


class CriterionRevision(BaseModel):
    id: UUID
    supersedes_id: UUID


class RevokedOut(BaseModel):
    id: UUID
    task_status: TaskStatus


class AttestedOut(BaseModel):
    id: UUID
    provider_verified: Literal[True]
    review_required: Literal[True]


class ReadinessTask(BaseModel):
    id: UUID
    key: str
    title: str
    status: TaskStatus
    blocked: bool
    # Blocked by a reason or a prerequisite, not only by missing approvals.
    dependency: bool
    required: int
    approved: int
    # Required criteria without any evidence.
    missing: int


class ReleaseReadiness(BaseModel):
    total: int
    done: int
    verified: int
    blocked: int
    required: int
    approved: int
    ready: bool
    # Only with `details=true`.
    tasks: list[ReadinessTask] = left_out()


# Agents

class AgentOut(BaseModel):
    id: UUID
    subject: str
    name: str | None
    permission: Literal["read", "claim", "disabled"]
    # null: every project of the workspace.
    project_ids: list[UUID] | None
    task_mode: Literal["all", "labeled"]


class AgentContext(BaseModel):
    project: ProjectOut
    # Without descriptions when asked for with `brief`.
    tasks: list[TaskFull | TaskBrief]
    limit: int
    next_offset: int | None


class ReadyTasks(BaseModel):
    tasks: list[TaskBrief]
    next_offset: int | None


class QueueProject(BaseModel):
    id: UUID
    key: str
    name: str


class QueuedTask(TaskBrief):
    project: QueueProject
    has_criteria: bool


class QueueCounts(BaseModel):
    standard: int
    complex: int
    in_progress: int


class AgentQueue(BaseModel):
    tasks: list[QueuedTask]
    counts: QueueCounts
    open_reviews: int
    paused_lanes: list[Lane]


class AgentName(BaseModel):
    subject: str
    name: str


class AgentEventOut(BaseModel):
    id: UUID
    agent_id: UUID
    agent: AgentName
    task_id: UUID | None
    task: TaskLink | None
    action: str
    note: str
    created_at: datetime


class AgentDeltaEvent(BaseModel):
    id: UUID
    action: str
    task_id: UUID | None
    note: str
    created_at: datetime


class AgentDelta(BaseModel):
    events: list[AgentDeltaEvent]
    cursor: UUID | None
    has_more: bool


class ContextRow(BaseModel):
    seq: int
    entity: str
    operation: Literal["INSERT", "UPDATE", "DELETE"]
    # The stored row after the change; its columns depend on `entity`.
    record: dict[str, Any]


class ContextChanges(BaseModel):
    changes: list[ContextRow]
    cursor: int
    has_more: bool


class LeaseOut(BaseModel):
    token: UUID
    expires_at: datetime
    # Only in a Hermes heartbeat: comments by others since the claim.
    new_comments: int = left_out()


class LeaseReleased(BaseModel):
    released: Literal[True]


class CodeBase(BaseModel):
    repository: str
    ref: str
    # null when `ref` is neither the default branch nor a full commit SHA, so the content is not pinned.
    commit_sha: str | None
    path: str


class CodeEntry(BaseModel):
    name: str
    path: str
    type: str
    size: int


class CodeFolder(CodeBase):
    type: Literal["dir"]
    entries: list[CodeEntry]
    entries_truncated: bool


class CodeFile(CodeBase):
    type: Literal["file"]
    size: int
    offset: int
    content: str
    next_offset: int | None


class TextPage(BaseModel):
    start: int
    end: int
    total_chars: int
    sha256: str
    content: str


class DescriptionPages(BaseModel):
    task: TextPage
    project: TextPage


class WorkPackProject(BaseModel):
    key: str
    name: str
    description: str
    description_truncated: bool


class WorkPackRepository(BaseModel):
    full_name: str
    provider: str
    instance: str
    default_branch: str


class WorkPackIssue(BaseModel):
    repository: str
    number: int | None
    state: str


class WorkPackComment(BaseModel):
    author: str
    kind: Literal["member", "agent", "gitea"]
    own: bool
    created_at: datetime
    body: str
    body_truncated: bool


class WorkPackPrerequisite(BaseModel):
    id: UUID
    key: str
    status: TaskStatus


class LastReview(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str


class WorkPackCriterion(BaseModel):
    id: UUID
    description: str
    description_truncated: bool
    required: bool
    passed: bool
    last_review: LastReview | None


class WorkPack(BaseModel):
    """Everything an agent needs to work on one task, in pages."""
    task: TaskFull
    description_truncated: bool
    description_pages: DescriptionPages
    blocker: str | None
    parent_id: UUID | None
    execution: ExecutionOut | None
    work_type: WorkType | None
    classification_pending: bool
    project: WorkPackProject
    parent: LinkedTask | None
    subtasks: list[LinkedTask]
    repositories: list[WorkPackRepository]
    issue: WorkPackIssue | None
    comments: list[WorkPackComment]
    prerequisites: list[WorkPackPrerequisite]
    checklist: list[ChecklistOut]
    criteria: list[WorkPackCriterion]
    next_offset: int | None
