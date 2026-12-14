"""Team roles. Each role can do everything the ones before it can."""

ROLES = ("agent", "admin", "owner")
_RANK = {r: i for i, r in enumerate(ROLES)}


def can(user, role: str) -> bool:
    """True if the user's role is at least `role`."""
    return _RANK.get(getattr(user, "role", ""), -1) >= _RANK[role]
