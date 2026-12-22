from __future__ import annotations

from silva.users.manager import get_active_user, is_owner
from silva.users.tiers import normalize_tier


def can_scan_updates(user: dict | None = None) -> bool:
    return True


def can_request_update(user: dict | None = None) -> bool:
    return True


def _is_chat_rep(user: dict) -> bool:
    role = str(user.get("role") or user.get("chat_role") or "").strip().lower().replace("_", " ")
    return "rep" in role or "representative" in role


def can_apply_update(user: dict | None = None) -> bool:
    """Owner can always apply. Admins and chat reps need the owner to turn this on."""
    active = user or get_active_user()
    if is_owner(active):
        return True
    from silva.users.admin_access import is_capability_enabled

    return is_capability_enabled(active, "apply_live_update")


def can_publish_update(user: dict | None = None) -> bool:
    return is_owner(user or get_active_user())


def update_permission_message(user: dict | None = None) -> str:
    active = user or get_active_user()
    if is_owner(active):
        return "You can apply this update."
    from silva.users.admin_access import is_capability_enabled

    if is_capability_enabled(active, "apply_live_update"):
        return "You can approve this update."
    if _is_chat_rep(active) or normalize_tier(active.get("tier")) >= 4:
        return "The owner has not allowed you to apply a live update yet."
    return "Ask an admin, chat rep, or the owner to update Silva for you."
