"""Projects API (D-049): ``/v1/projects`` and moving runs between projects.

Projects live in the same key-value storage as the evaluation documents, shared per repository, so the
projects of evaluation experiments show up next to the user's own projects.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from mal_copilot.lco.models import RunSummary
from mal_copilot.pipeline import Copilots
from mal_copilot.projects import Project, ProjectConflict, ProjectStore
from mal_copilot.storage.kv import KeyValueStore, build_kv

_KV: dict[int, KeyValueStore] = {}


def kv_for(c: Copilots) -> KeyValueStore:
    """One key-value store per repository (evaluation documents and projects share it)."""
    key = id(c.repo)
    if key not in _KV:
        _KV[key] = build_kv(c.settings)
    return _KV[key]


def projects_for(c: Copilots) -> ProjectStore:
    return ProjectStore(kv_for(c))


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


class RunProjectBody(BaseModel):
    project_id: str | None = None


def _stats(runs: list[RunSummary]) -> dict[str, Any]:
    last = max((r.last_activity or r.created_at for r in runs), default=None)
    return {
        "run_count": len(runs),
        "branch_count": sum(1 for r in runs if r.forked_from is not None),
        "last_activity": last.isoformat() if last else None,
    }


def project_json(project: Project, runs: list[RunSummary]) -> dict[str, Any]:
    return project.model_dump(mode="json") | _stats(runs)


def install(app: FastAPI, copilots_dependency: Any) -> None:
    C = Depends(copilots_dependency)

    @app.get("/v1/projects")
    def list_projects(c: Copilots = C) -> dict[str, Any]:
        """All projects with their run statistics, plus the statistics of runs without a project."""
        by_project: dict[str, list[RunSummary]] = defaultdict(list)
        for run in c.repo.list_runs(limit=None):
            by_project[run.project_id or ""].append(run)
        projects = projects_for(c).list()
        known = {p.project_id for p in projects}
        return {
            "projects": [project_json(p, by_project.get(p.project_id, [])) for p in projects],
            "unassigned": _stats(
                [r for pid, runs in by_project.items() if pid == "" or pid not in known for r in runs]
            ),
        }

    @app.post("/v1/projects", status_code=201)
    def create_project(body: ProjectBody, c: Copilots = C) -> dict[str, Any]:
        return project_json(projects_for(c).create(body.name, body.description), [])

    @app.get("/v1/projects/{project_id}")
    def get_project(project_id: str, c: Copilots = C) -> dict[str, Any]:
        project = projects_for(c).get(project_id)
        return project_json(project, c.repo.list_runs(limit=None, project_id=project_id))

    @app.patch("/v1/projects/{project_id}")
    def update_project(project_id: str, body: ProjectPatch, c: Copilots = C) -> dict[str, Any]:
        project = projects_for(c).update(project_id, body.name, body.description)
        return project_json(project, c.repo.list_runs(limit=None, project_id=project_id))

    @app.delete("/v1/projects/{project_id}", status_code=204)
    def delete_project(project_id: str, c: Copilots = C) -> None:
        store = projects_for(c)
        store.get(project_id)
        if c.repo.list_runs(limit=1, project_id=project_id):
            raise ProjectConflict(
                "the project still contains runs; move them to another project first", "PROJECT_NOT_EMPTY"
            )
        store.delete(project_id)

    @app.put("/v1/runs/{run_id}/project")
    def move_run(run_id: str, body: RunProjectBody, c: Copilots = C) -> dict[str, Any]:
        """Move a run (not its branches: each branch is its own run) into a project, or out of all."""
        if body.project_id:
            projects_for(c).get(body.project_id)
        c.repo.get_run(run_id)
        c.repo.set_project(run_id, body.project_id or None)
        return {"run_id": run_id, "project_id": body.project_id or None}
