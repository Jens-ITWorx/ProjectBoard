"""Shared types and validators without HTTP routes, authentication or server startup."""
from typing import Literal
from pydantic import BaseModel, Field

Priority = Literal["critical", "high", "normal", "low"]
ProjectStatus = Literal["idea","planned","active","paused","maintenance","archived"]
TaskStatus = Literal["inbox","backlog","ready","in_progress","verification","done","cancelled"]


class TaskCreate(BaseModel):
    title: str = Field(min_length=1,max_length=300)
    description: str = Field(default="",max_length=20000)
    priority: Priority = "normal"


class EventInput(BaseModel):
    external_id:str=Field(min_length=1,max_length=200)
    kind:str=Field(min_length=1,max_length=64)
    title:str=Field(min_length=1,max_length=300)
    summary:str=Field(default="",max_length=10000)
    reference:str=Field(default="",max_length=2000)
