from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["todo", "in_progress", "done"]
Priority = Literal["none", "low", "medium", "high"]
View = Literal["all", "inbox", "today", "overdue"]
EntryKind = Literal["note", "bookmark"]
SearchKind = Literal["project", "task", "note", "bookmark"]


class DTO(BaseModel):
    model_config = ConfigDict(frozen=True)


class Record(DTO):
    id: str
    revision: int
    created_at: datetime
    updated_at: datetime


class Project(Record):
    name: str
    description: str
    archived_at: datetime | None
    task_count: int = 0
    entry_count: int = 0


class Task(Record):
    project_id: str | None
    title: str
    description: str
    status: Status
    priority: Priority
    due_date: date | None
    completed_at: datetime | None


class Entry(Record):
    kind: EntryKind
    project_id: str | None
    title: str
    body: str
    url: str | None
    tag_ids: list[str] = Field(default_factory=list)


class Tag(Record):
    name: str
    normalized_name: str


class Attachment(DTO):
    id: str
    entry_id: str
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class Settings(DTO):
    timezone: str
    revision: int
    data_dir: str
    schema_version: int
    today: date


class SearchResult(DTO):
    id: str
    kind: SearchKind
    title: str
    project_id: str | None
    project_name: str | None
    updated_at: datetime


T = TypeVar("T")


class Page(DTO, Generic[T]):
    items: list[T]
    total: int
    next_offset: int | None
