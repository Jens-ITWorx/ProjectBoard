"""Preview bounded, project-scoped task imports and export task snapshots."""

from collections import defaultdict
import hashlib
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from . import responses as out
from .auth import identity
from .core import READ, WRITE, TaskCreate, get_project
from .core_models import Task
from .database import session_factory
from .detail_routes import Item
from .graph import has_cycle
from .task_details import ChecklistItem, TaskDependency
from .verification_models import Criterion
from .verification_routes import CriterionInput
from .workspaces import require_human

router = APIRouter(prefix="/api/v1/projects/{pid}")
MAX_TASKS = 500
MAX_DOCUMENT = 1_000_000
SourceId = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9._:-]+$")]
CHECKBOX = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+(.+?)\s*$")


class TransferTask(TaskCreate):
    source_id: SourceId
    parent: SourceId | None = None
    prerequisites: list[SourceId] = Field(default_factory=list, max_length=100)
    checklist: list[Item] = Field(default_factory=list, max_length=200)
    criteria: list[CriterionInput] = Field(default_factory=list, max_length=100)


class Snapshot(BaseModel):
    schema_version: Literal[1] = 1
    tasks: list[TransferTask] = Field(max_length=MAX_TASKS)


class RoadmapTask(BaseModel):
    id: SourceId
    title: str = Field(min_length=1, max_length=300)
    dependencies: list[SourceId] = Field(default_factory=list, max_length=100)
    checklist: list[str] = Field(default_factory=list, max_length=200)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=100)


class Roadmap(BaseModel):
    schema_version: Literal[1]
    tasks: list[RoadmapTask] = Field(max_length=MAX_TASKS)


class ImportRequest(BaseModel):
    format: Literal["markdown", "roadmap", "snapshot"]
    document: str = Field(min_length=1, max_length=MAX_DOCUMENT)


def parse_import(request: ImportRequest) -> list[TransferTask]:
    try:
        if request.format == "snapshot":
            return Snapshot.model_validate_json(request.document).tasks
        if request.format == "roadmap":
            roadmap = Roadmap.model_validate_json(request.document)
            return [
                TransferTask(
                    source_id=task.id,
                    title=task.title,
                    prerequisites=task.dependencies,
                    checklist=[Item(title=title) for title in task.checklist],
                    criteria=[CriterionInput(description=text) for text in task.acceptance_criteria],
                )
                for task in roadmap.tasks
            ]

        tasks = []
        fence = None
        for line in request.document.splitlines():
            marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if marker:
                char = marker[1][0]
                if fence == char:
                    fence = None
                elif fence is None:
                    fence = char
                continue
            check = CHECKBOX.match(line) if not fence else None
            if check:
                if len(tasks) == MAX_TASKS:
                    raise HTTPException(422, f"Import exceeds {MAX_TASKS} tasks")
                title = check[1]
                digest = hashlib.sha256(" ".join(title.casefold().split()).encode()).hexdigest()
                tasks.append(TransferTask(source_id=f"markdown:{digest}", title=title))
        return tasks
    except ValidationError:
        raise HTTPException(422, "Invalid project import document") from None


def source_id(task: Task) -> str:
    return task.import_key or f"project:{task.project_id}:{task.number}"


def prepare(db, pid: UUID, request: ImportRequest):
    imported = parse_import(request)
    if not imported:
        raise HTTPException(422, "No tasks found in the document")
    existing = {
        source_id(task): task.id
        for task in db.scalars(select(Task).where(Task.project_id == pid))
    }
    pending: dict[str, TransferTask] = {}
    for task in imported:
        if task.source_id not in existing:
            pending.setdefault(task.source_id, task)
    known = existing.keys() | pending.keys()
    parents = []
    prerequisites = []
    for key, task in pending.items():
        required = set(task.prerequisites)
        if task.parent is not None:
            required.add(task.parent)
            parents.append((key, task.parent))
        if not required <= known:
            raise HTTPException(422, "Import refers to an unknown task in this project")
        prerequisites.extend((key, dependency) for dependency in set(task.prerequisites))
    for edges in (parents, prerequisites):
        if has_cycle(edges):
            raise HTTPException(422, "Import task relations contain a cycle")
    return existing, pending, len(imported) - len(pending)


@router.post("/imports/preview", responses=out.returns(out.ImportPreview))
def preview(pid: UUID, request: ImportRequest, subject: str = Depends(identity)):
    with session_factory()() as db:
        project = get_project(db, pid, subject, WRITE)
        require_human(db, project.workspace_id, subject)
        _, pending, duplicates = prepare(db, pid, request)
        return {
            "new": len(pending),
            "duplicates": duplicates,
            "tasks": [{"source_id": key, "title": task.title} for key, task in pending.items()],
        }


@router.post("/imports", responses=out.returns(out.ImportResult))
def apply_import(pid: UUID, request: ImportRequest, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE, lock=True)
        require_human(db, project.workspace_id, subject)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        ids, pending, duplicates = prepare(db, pid, request)
        rows = {}
        for key, task in pending.items():
            row = Task(
                project_id=pid,
                number=project.next_task_number,
                import_key=key,
                title=task.title,
                description=task.description,
                priority=task.priority,
            )
            project.next_task_number += 1
            db.add(row)
            rows[key] = row
        db.flush()
        ids.update({key: row.id for key, row in rows.items()})
        for key, task in pending.items():
            row = rows[key]
            if task.parent is not None:
                row.parent_id = ids[task.parent]
            db.add_all(
                TaskDependency(task_id=row.id, prerequisite_id=ids[dependency])
                for dependency in set(task.prerequisites)
            )
            db.add_all(ChecklistItem(task_id=row.id, **item.model_dump()) for item in task.checklist)
            db.add_all(Criterion(task_id=row.id, **criterion.model_dump()) for criterion in task.criteria)
        return {"created": len(rows), "duplicates": duplicates}


@router.get("/snapshot", response_model=Snapshot)
def snapshot(pid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        get_project(db, pid, subject, READ)
        tasks = list(db.scalars(select(Task).where(Task.project_id == pid).order_by(Task.number).limit(MAX_TASKS + 1)))
        if len(tasks) > MAX_TASKS:
            raise HTTPException(413, f"Snapshot exceeds {MAX_TASKS} tasks")
        ids = {task.id: source_id(task) for task in tasks}
        checklist = defaultdict(list)
        for item in db.scalars(select(ChecklistItem).where(ChecklistItem.task_id.in_(ids)).order_by(*ChecklistItem.in_order())):
            checklist[item.task_id].append(Item(title=item.title, done=item.done))
        criteria = defaultdict(list)
        for criterion in db.scalars(
            select(Criterion).where(Criterion.task_id.in_(ids), Criterion.active.is_(True)).order_by(*Criterion.in_order())
        ):
            criteria[criterion.task_id].append(CriterionInput(description=criterion.description, required=criterion.required))
        prerequisites = defaultdict(list)
        for link in db.scalars(select(TaskDependency).where(TaskDependency.task_id.in_(ids), TaskDependency.prerequisite_id.in_(ids))):
            prerequisites[link.task_id].append(ids[link.prerequisite_id])

        try:
            result = Snapshot(tasks=[
                TransferTask(
                    source_id=ids[task.id],
                    title=task.title,
                    description=task.description,
                    priority=task.priority,
                    parent=ids.get(task.parent_id),
                    prerequisites=sorted(prerequisites[task.id]),
                    checklist=checklist[task.id],
                    criteria=criteria[task.id],
                )
                for task in tasks
            ])
        except ValidationError:
            raise HTTPException(413, "Snapshot contains a task above the export limits") from None
        if len(result.model_dump_json()) > MAX_DOCUMENT:
            raise HTTPException(413, "Snapshot exceeds the import document limit. Use the full project export for archival.")
        return result
