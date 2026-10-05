from __future__ import annotations

import ckan.plugins.toolkit as toolkit


def _galaxy_org_names() -> set[str]:
    """
    Return the set of org names for which Galaxy features are enabled.
    Reads CKAN__CKANEXT__IWMGALAXY__ORG_NAMES (comma-separated).
    """
    raw = toolkit.config.get("ckanext.iwmgalaxy.org_names", "")
    return {n.strip() for n in raw.split(",") if n.strip()}


def is_galaxy_org(owner_org_id: str) -> bool:
    """Return True when *owner_org_id* (UUID or name) is in the configured Galaxy orgs."""
    if not owner_org_id:
        return False
    allowed = _galaxy_org_names()
    if not allowed:
        return False
    try:
        org = toolkit.get_action("organization_show")(
            {"ignore_auth": True}, {"id": owner_org_id}
        )
        return org.get("name") in allowed
    except Exception:
        return False


def get_galaxy_url() -> str:
    """Return the configured Galaxy base URL."""
    return toolkit.config.get("ckanext.iwmgalaxy.galaxy_url", "")


def get_user_galaxy_api_key(username: str) -> str:
    """Return Galaxy API key stored in user's plugin_extras, or empty string."""
    if not username:
        return ""
    try:
        user = toolkit.get_action("user_show")(
            {"ignore_auth": True}, {"id": username}
        )
        extras = user.get("plugin_extras") or {}
        return extras.get("iwmgalaxy", {}).get("api_key", "")
    except Exception:
        return ""


def current_user_has_galaxy_key() -> bool:
    """Return True if the currently logged-in user has a Galaxy API key stored."""
    try:
        username = toolkit.c.user
        return bool(get_user_galaxy_api_key(username))
    except Exception:
        return False


def set_user_galaxy_api_key(username: str, api_key: str) -> None:
    """Store Galaxy API key in user's plugin_extras."""
    user = toolkit.get_action("user_show")(
        {"ignore_auth": True}, {"id": username}
    )
    extras = dict(user.get("plugin_extras") or {})
    extras.setdefault("iwmgalaxy", {})["api_key"] = api_key
    toolkit.get_action("user_patch")(
        {"user": username, "ignore_auth": True},
        {"id": user["id"], "plugin_extras": extras},
    )


def user_can_export(pkg_dict: dict) -> bool:
    """Return True if the current user is an admin or editor of the Galaxy org."""
    username = toolkit.c.user
    if not username:
        return False
    owner_org = pkg_dict.get("owner_org", "")
    if not is_galaxy_org(owner_org):
        return False
    try:
        allowed = set()
        for capacity in ("admin", "editor"):
            for member_id, _obj_type, _cap in toolkit.get_action("member_list")(
                {"ignore_auth": True},
                {"id": owner_org, "object_type": "user", "capacity": capacity},
            ):
                allowed.add(member_id)
        user_obj = toolkit.get_action("user_show")(
            {"ignore_auth": True}, {"id": username}
        )
        return user_obj.get("id") in allowed
    except Exception:
        return False
