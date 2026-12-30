"""Mission Control public interface."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from carvy.core.config import BACKEND_ROOT

from .manager import MissionControlManager
from .models import (
    ACTIVE_STATUSES,
    LIFECYCLE,
    TERMINAL_STATUSES,
    InvalidTransition,
    MissionNotFound,
    MissionRegion,
    MissionStatus,
    can_transition,
    is_active,
    is_terminal,
)
from .store import MissionStore

_MANAGER_LOCK = threading.Lock()
_MANAGER: MissionControlManager | None = None


def default_db_path() -> Path:
    configured = os.getenv("CARVY_MISSION_DB_PATH", "").strip()
    if configured:
        return Path(configured)
    return BACKEND_ROOT / "data" / "mission_control.db"


def create_manager(path: str | Path | None = None, *, recover: bool = False) -> MissionControlManager:
    manager = MissionControlManager(path or default_db_path())
    if recover:
        manager.recover_interrupted()
    return manager


def get_mission_manager() -> MissionControlManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            _MANAGER = create_manager(recover=True)
        return _MANAGER


def set_mission_manager(manager: MissionControlManager | None) -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        _MANAGER = manager


__all__ = [
    "ACTIVE_STATUSES",
    "InvalidTransition",
    "LIFECYCLE",
    "MissionControlManager",
    "MissionNotFound",
    "MissionRegion",
    "MissionStatus",
    "MissionStore",
    "TERMINAL_STATUSES",
    "can_transition",
    "create_manager",
    "default_db_path",
    "get_mission_manager",
    "is_active",
    "is_terminal",
    "set_mission_manager",
]
