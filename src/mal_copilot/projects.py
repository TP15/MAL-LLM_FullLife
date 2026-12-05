"""Projects: named folders that group runs and their branches (D-049).

A project is created first; runs are started in it, and branch runs (D-041) inherit the project of
their parent, so all variants of a model live in one place. Every evaluation experiment gets its own
project (``eval-<experiment id>``). A project is one JSON document ``projects/<id>.json`` in the same
key-value storage as the evaluation documents (D-015); the run stores only the ``project_id``. The
project is organisational only: it never enters a copilot's context.
"""

from __future__ import annotations

import builtins
import hashlib
import re
import threading
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from mal_copilot.errors import MalCopilotError
from mal_copilot.lco.ids import new_uuid
from mal_copilot.lco.models import utcnow
from mal_copilot.storage.kv import KeyValueStore

ProjectKind = Literal["user", "evaluation"]
PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class ProjectError(MalCopilotError):
    pass


class ProjectNotFound(ProjectError):
    pass


class ProjectConflict(ProjectError):
    pass


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    kind: ProjectKind = "user"
    created_at: AwareDatetime
    updated_at: AwareDatetime


class ProjectStore:
    def __init__(self, kv: KeyValueStore) -> None:
        self.kv = kv
        self._lock = threading.RLock()

    @staticmethod
    def _key(project_id: str) -> str:
        return f"projects/{project_id}.json"

    def get(self, project_id: str) -> Project:
        text = self.kv.read(self._key(project_id)) if PROJECT_ID.match(project_id) else None
        if text is None:
            raise ProjectNotFound(f"unknown project {project_id!r}", "UNKNOWN_PROJECT")
        return Project.model_validate_json(text)

    def exists(self, project_id: str) -> bool:
        return bool(PROJECT_ID.match(project_id)) and self.kv.read(self._key(project_id)) is not None

    def list(self) -> builtins.list[Project]:
        docs = (self.kv.read(k) for k in self.kv.list("projects/"))
        projects = [Project.model_validate_json(t) for t in docs if t]
        return sorted(projects, key=lambda p: p.created_at, reverse=True)

    def create(
        self,
        name: str,
        description: str = "",
        kind: ProjectKind = "user",
        project_id: str | None = None,
    ) -> Project:
        name = name.strip()
        if not name:
            raise ProjectError("a project needs a name", "PROJECT_NAME_REQUIRED")
        project_id = project_id or new_uuid()[:8]
        if not PROJECT_ID.match(project_id):
            raise ProjectError(f"invalid project id {project_id!r}", "INVALID_PROJECT_ID")
        now = utcnow()
        with self._lock:
            if self.exists(project_id):
                raise ProjectConflict(f"project {project_id} already exists", "PROJECT_EXISTS")
            project = Project(
                project_id=project_id,
                name=name,
                description=description.strip(),
                kind=kind,
                created_at=now,
                updated_at=now,
            )
            self.kv.write(self._key(project_id), project.model_dump_json(indent=1))
        return project

    def ensure(self, project_id: str, name: str, description: str, kind: ProjectKind) -> Project:
        """Create the project unless it exists (evaluation experiments)."""
        with self._lock:
            if self.exists(project_id):
                return self.get(project_id)
            return self.create(name, description, kind, project_id)

    def update(self, project_id: str, name: str | None = None, description: str | None = None) -> Project:
        with self._lock:
            project = self.get(project_id)
            changes: dict[str, object] = {"updated_at": utcnow()}
            if name is not None:
                if not name.strip():
                    raise ProjectError("a project needs a name", "PROJECT_NAME_REQUIRED")
                changes["name"] = name.strip()
            if description is not None:
                changes["description"] = description.strip()
            project = Project.model_validate(project.model_dump() | changes)
            self.kv.write(self._key(project_id), project.model_dump_json(indent=1))
            return project

    def delete(self, project_id: str) -> None:
        """Remove the project document (the API refuses this while runs are in the project)."""
        self.get(project_id)
        self.kv.delete(self._key(project_id))


def evaluation_project_id(experiment_id: str) -> str:
    """``eval-<experiment id>`` as a valid project id (lower case; a hash keeps distinct ids distinct)."""
    slug = re.sub(r"[^a-z0-9-]+", "-", experiment_id.lower()).strip("-") or "experiment"
    if slug != experiment_id:
        slug = f"{slug[:48]}-{hashlib.sha1(experiment_id.encode()).hexdigest()[:4]}"
    return f"eval-{slug}"[:64]
