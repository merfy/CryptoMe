"""Extensible registry for CryptoMe research subprojects and strategies."""

from __future__ import annotations

import importlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from crypto_core.paths import PROJECTS_DIR

StrategyStatus = Literal[
    "research_failed",
    "research_active",
    "paper_ready",
    "live_ready",
]


@dataclass(frozen=True)
class StrategyMeta:
    id: str
    name: str
    version: str
    status: StrategyStatus
    summary: str
    validation_passed: bool | None = None
    gates: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResearchProject:
    id: str
    title: str
    subtitle: str
    category: str
    description: str
    status: StrategyStatus
    route_prefix: str
    ui_path: str
    order: int = 50
    ui_mode: Literal["standalone", "strategy_lab"] = "standalone"
    lab_kind: Literal["single_coin", "portfolio"] | None = None
    strategies: tuple[StrategyMeta, ...] = ()
    router_factory: Callable[[], Any] | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "subtitle": self.subtitle,
            "category": self.category,
            "description": self.description,
            "status": self.status,
            "route_prefix": self.route_prefix,
            "ui_path": self.ui_path,
            "order": self.order,
            "ui_mode": self.ui_mode,
            "lab_kind": self.lab_kind,
            "strategies": [item.to_dict() for item in self.strategies],
        }


class ProjectRegistry:
    def __init__(self) -> None:
        self._projects: dict[str, ResearchProject] = {}

    def register(self, project: ResearchProject) -> None:
        self._projects[project.id] = project

    def get(self, project_id: str) -> ResearchProject | None:
        return self._projects.get(project_id)

    def list_projects(self) -> list[ResearchProject]:
        return sorted(
            self._projects.values(),
            key=lambda item: (item.order, item.id),
        )


def discover_projects(projects_dir: Path | None = None) -> ProjectRegistry:
    """Discover all subprojects defining ``projects/<name>/project.py`` with ``PROJECT``."""
    registry = ProjectRegistry()
    root = projects_dir or PROJECTS_DIR
    if not root.is_dir():
        return registry

    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue
        project_file = entry / "project.py"
        if not project_file.is_file():
            continue
        module_name = f"projects.{entry.name}.project"
        module = importlib.import_module(module_name)
        project = getattr(module, "PROJECT", None)
        if isinstance(project, ResearchProject):
            registry.register(project)
    return registry
