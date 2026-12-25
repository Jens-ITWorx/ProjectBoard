from uuid import UUID,uuid4
from datetime import date
from sqlalchemy import ForeignKey,String,Text,JSON,Date,UniqueConstraint,CheckConstraint
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

class Milestone(Base):
    __tablename__="milestone"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id"),index=True)
    name:Mapped[str]=mapped_column(String(200))
    due_date:Mapped[date|None]=mapped_column(Date)

class TaskPlan(Base):
    __tablename__="task_plan"
    task_id:Mapped[UUID]=mapped_column(ForeignKey("task.id"),primary_key=True)
    assignee:Mapped[str|None]=mapped_column(String(255),index=True)
    due_date:Mapped[date|None]=mapped_column(Date)
    milestone_id:Mapped[UUID|None]=mapped_column(ForeignKey("milestone.id"))

class SavedView(Base):
    __tablename__="saved_view"
    __table_args__=(UniqueConstraint("workspace_id","subject","name"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    workspace_id:Mapped[UUID]=mapped_column(ForeignKey("workspace.id"))
    subject:Mapped[str]=mapped_column(String(255))
    name:Mapped[str]=mapped_column(String(200))
    filters:Mapped[dict]=mapped_column(JSON)

class TaskTemplate(Base):
    __tablename__="task_template"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    workspace_id:Mapped[UUID]=mapped_column(ForeignKey("workspace.id"))
    name:Mapped[str]=mapped_column(String(200))
    tasks:Mapped[list]=mapped_column(JSON)


class RecurringSchedule(Base):
    __tablename__ = "recurring_schedule"
    __table_args__ = (
        CheckConstraint("interval_days BETWEEN 1 AND 365", name="ck_recurring_interval_days"),
        UniqueConstraint("project_id", "template_id", name="uq_recurring_project_template"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id"))
    template_id: Mapped[UUID] = mapped_column(ForeignKey("task_template.id"), index=True)
    interval_days: Mapped[int]
    next_due: Mapped[date] = mapped_column(Date, index=True)
