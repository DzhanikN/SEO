"""Administrator-only routes. Bind to the same authorization dependency as project settings."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Memory(Input):
    text: str = Field(max_length=3000)


class Question(Input):
    mode: Literal["chat", "plan", "explain", "fix", "developer", "keywords", "clusters", "content",
                  "competitors", "review", "monthly"] = "chat"
    text: str = Field(default="", max_length=3000)
    task_id: int | None = Field(default=None, ge=1, le=2**63-1)


class Settings(Input):
    auto: bool
    daily_limit: int = Field(ge=1, le=20)


class Competitor(Input):
    site: str = Field(min_length=1, max_length=255)


class NewTask(Input):
    title: str = Field(min_length=1, max_length=160)
    detail: str = Field(default="", max_length=3000)
    check: str = Field(default="", max_length=500)
    priority: int = Field(default=2, ge=1, le=3)
    owner: str = Field(default="", max_length=80)
    due: str = Field(default="", max_length=10)


class TaskPatch(NewTask):
    title: str = Field(default="", min_length=1, max_length=160)
    status: Literal["todo", "doing", "review", "done", "dismissed"] = "todo"


def install(app, admin, engine):
    router = APIRouter(prefix="/api/projects/{pid}/assistant", dependencies=[Depends(admin)])

    @router.get("")
    def state(pid: int):
        return engine.state(pid)

    @router.post("/preview")
    def preview(pid: int, data: Question):
        return engine.preview(pid, **data.model_dump())

    @router.post("/chat")
    def chat(pid: int, data: Question):
        engine.chat(pid, **data.model_dump())
        return engine.state(pid)

    @router.post("/settings")
    def settings(pid: int, data: Settings):
        if data.auto and not engine.state(pid)["ready"]:
            raise ValueError("Подключите AI Studio перед включением автоматического планирования.")
        engine.ws.settings(pid, data.auto, data.daily_limit)
        return engine.state(pid)

    @router.post("/memory")
    def memory(pid: int, data: Memory):
        engine.set_memory(pid, data.text)
        return engine.state(pid)

    @router.post("/clear")
    def clear(pid: int):
        with engine.exclusive(pid):
            engine.ws.clear_chat(pid)
        return engine.state(pid)

    @router.post("/tasks")
    def create_task(pid: int, data: NewTask):
        engine.edit(pid, data.model_dump())
        return engine.state(pid)

    @router.post("/tasks/{tid}")
    def edit_task(pid: int, tid: int, data: TaskPatch):
        engine.edit(pid, data.model_dump(exclude_unset=True), tid)
        return engine.state(pid)

    @router.post("/competitors")
    def add(pid: int, data: Competitor):
        engine.competitor(pid, data.site)
        return engine.state(pid)

    @router.post("/competitors/remove")
    def remove(pid: int, data: Competitor):
        engine.competitor(pid, data.site, remove=True)
        return engine.state(pid)

    app.include_router(router)
