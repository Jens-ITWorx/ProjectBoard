// Readable text for API error details. The backend detail stays available on ApiError.detail.
import {activeMessages} from "../i18n/core";
import type {Messages} from "../i18n/en";

type ErrorKey = keyof Messages["errors"];
// Backend detail -> catalog key. Unknown details are shown as sent, except for server errors (5xx).
const messages: Record<string, ErrorKey> = {
  "Project archived": "projectArchived",
  "Project key already exists": "projectKeyExists",
  "Project not found": "projectNotFound",
  "Task not found": "taskNotFound",
  "Task unavailable": "taskUnavailable",
  "Task closed": "taskClosed",
  "Task changed": "status409",
  "Repeat date out of range": "status409",
  "Task has an unresolved blocker": "taskBlocked",
  "Prerequisites not completed": "prerequisitesOpen",
  "Required acceptance criteria not verified": "criteriaOpen",
  "Checklist incomplete": "checklistOpen",
  "Subtasks incomplete": "subtasksOpen",
  "Dependency cycle": "dependencyCycle",
  "Parent cycle": "parentCycle",
  "Relations must stay within project": "relationsOutside",
  "Valid task lease required": "leaseRequired",
  "Lease invalid or expired": "leaseInvalid",
  "Task already claimed": "alreadyClaimed",
  "Release task lease first": "releaseLease",
  "Milestone not found": "milestoneNotFound",
  "Unlink milestone tasks first": "milestoneHasTasks",
  "Template not found": "templateNotFound",
  "View not found": "viewNotFound",
  "Item not found": "itemNotFound",
  "Repository not found": "repositoryNotFound",
  "Evidence not found": "evidenceNotFound",
  "Criterion not found": "criterionNotFound",
  "Active criterion not found": "criterionRevised",
  "Criterion or linked repository not found": "criterionOrRepo",
  "Independent review required": "independentReview",
  "Assignee is not a member of this workspace": "assigneeNotMember",
  "Explain how you checked your own evidence": "selfReviewNote",
  "Independent rejection required": "independentRejection",
  "Provider did not confirm evidence": "providerUnconfirmed",
  "Provider instance mismatch": "providerMismatch",
  "Provider access denied": "providerDenied",
  "Provider not configured": "providerMissing",
  "Provider request failed": "providerFailed",
  "Provider attestation failed": "attestationFailed",
  "Synchronization failed": "syncFailed",
  "Integration unavailable": "integrationUnavailable",
  "Integration secret unavailable": "integrationSecret",
  "Only failed events may be replayed": "replayOnlyFailed",
  "Proposal already accepted": "proposalAccepted",
  "Proposal unavailable": "proposalUnavailable",
  "Workspace access denied": "workspaceDenied",
  "Agent permission denied": "agentDenied",
  "Agent write permission denied": "agentWriteDenied",
  "Agent cannot perform administrative or unleased operations": "agentNotHuman",
  "Authentication not configured": "authMissing",
  "Remove recurring schedules before deleting this template": "templateRepeats",
  "Template already scheduled for this project": "alreadyRepeats",
  "Schedule not found": "scheduleNotFound",
  "Repository already synchronizes issues for another project": "issuesElsewhere",
  "Issue sync requires a repository on the configured Gitea instance": "issuesGiteaOnly",
  "Repository not linked to project": "repositoryNotLinked",
  "Comment already posted to Gitea": "commentPosted",
  "No tasks found in the document": "importEmpty",
  "Invalid project import document": "importInvalid",
  "Import refers to an unknown task in this project": "importUnknown",
  "Import task relations contain a cycle": "importCycle",
  "Task status changed. Refresh the board and try again.": "boardChanged",
  "This agent has worked on tasks; disable it instead": "agentWorked",
  "A reason is required": "reasonRequired",
  "Only the current execution of an open task can be withdrawn": "executionNotCurrent",
  "Explicit Hermes project grants required": "explicitGrants",
  "Explicit executor project grants required": "explicitGrants",
  "Agent project grants must stay within the workspace": "grantsOutside",
  "Wait for the pending executor before reclassifying this task": "executorPending",
  "Execution-backed task cannot be reclassified as analysis": "executionBacked",
  "Work type scope includes another project or unknown task": "taskNotFound",
};

const byStatus: Record<number, ErrorKey> = {
  401: "status401",
  403: "status403",
  404: "status404",
  409: "status409",
  413: "status413",
};

type ValidationItem = {loc?: unknown[]; msg?: string};

/** Readable text for an API answer, in the given catalog (by default the language on screen). */
export function readableError(status: number, detail: unknown, m: Messages = activeMessages()): string {
  const e = m.errors;
  // No catalog yet (it loads before the first render, so only in theory): the plain detail or the status.
  if (!e) return typeof detail === "string" && detail && status < 500 ? detail : `HTTP ${status}`;
  if (status === 0) return e.network;
  if (status === 401) return e.status401;
  if (Array.isArray(detail)) {
    const parts = (detail as ValidationItem[]).slice(0, 3).map(item => {
      const field = (item.loc ?? []).filter(p => p !== "body" && p !== "query" && p !== "path").join(".");
      return field ? `${field} — ${item.msg ?? e.invalid}` : (item.msg ?? e.invalid);
    });
    return e.validation.replace("{details}", parts.join("; "));
  }
  // Bulk changes name the task that stopped them: {detail, task}.
  if (detail && typeof detail === "object" && "task" in detail && "detail" in detail) {
    const inner = detail as {detail: unknown; task: unknown};
    return e.forTask.replace("{message}", readableError(status, inner.detail, m)).replace("{task}", String(inner.task));
  }
  if (typeof detail === "string" && messages[detail]) return e[messages[detail]];
  // A server failure's own detail is internal (and English): the user gets the plain explanation instead.
  if (status >= 500) return e.server;
  if (typeof detail === "string" && detail) return detail;
  return byStatus[status] ? e[byStatus[status]] : e.requestFailed.replace("{status}", String(status));
}
