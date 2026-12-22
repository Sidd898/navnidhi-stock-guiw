"""Compatibility shim — sign-in and roles now live in app/auth.py (they protect the whole app, not only RM)."""
from ..auth import (PERMISSIONS, ROLES, can, current_user, public, require)  # noqa: F401


def with_role_can(detail: dict, user: dict | None) -> dict:
    """Entry detail payloads carry `can` flags (edit / reverse) — corrections are admin-only."""
    if isinstance(detail, dict) and isinstance(detail.get("can"), dict):
        perm = {"edit": "rm.edit", "reverse": "rm.reverse"}
        detail["can"] = {k: bool(v) and can(user, perm.get(k, "rm.reverse")) for k, v in detail["can"].items()}
    return detail
