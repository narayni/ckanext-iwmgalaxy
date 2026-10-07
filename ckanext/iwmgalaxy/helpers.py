from ckan.plugins import toolkit


def _galaxy_org_names() -> set:
    raw = toolkit.config.get("ckanext.iwmgalaxy.org_names", "")
    return {n.strip() for n in raw.split(",") if n.strip()}


def is_galaxy_org(owner_org_id: str) -> bool:
    if not owner_org_id:
        return False
    names = _galaxy_org_names()
    if not names:
        return False
    try:
        org = toolkit.get_action("organization_show")(
            {"ignore_auth": True}, {"id": owner_org_id}
        )
        return org.get("name") in names
    except toolkit.ObjectNotFound:
        return False


def get_galaxy_url() -> str:
    return toolkit.config.get("ckanext.iwmgalaxy.galaxy_url", "")


def _sysadmin_context() -> dict:
    site_user = toolkit.get_action("get_site_user")({"ignore_auth": True}, {})
    return {"user": site_user["name"], "ignore_auth": True}


def get_user_galaxy_api_key(username: str) -> str:
    if not username:
        return ""
    try:
        user = toolkit.get_action("user_show")(
            _sysadmin_context(),
            {"id": username, "include_plugin_extras": True},
        )
        extras = user.get("plugin_extras") or {}
        return extras.get("iwmgalaxy", {}).get("api_key", "")
    except Exception:
        return ""


def current_user_has_galaxy_key() -> bool:
    username = toolkit.c.user
    return bool(get_user_galaxy_api_key(username))


def get_user_ckan_token(username: str) -> str:
    """Return stored CKAN API token for Galaxy export, or empty string."""
    if not username:
        return ""
    try:
        user = toolkit.get_action("user_show")(
            _sysadmin_context(),
            {"id": username, "include_plugin_extras": True},
        )
        extras = user.get("plugin_extras") or {}
        return extras.get("iwmgalaxy", {}).get("ckan_token", "")
    except Exception:
        return ""


def set_user_ckan_token(username: str, token: str) -> None:
    """Store CKAN API token in user plugin_extras for Galaxy export."""
    context = _sysadmin_context()
    user = toolkit.get_action("user_show")(
        context, {"id": username, "include_plugin_extras": True}
    )
    extras = user.get("plugin_extras") or {}
    galaxy_extras = extras.get("iwmgalaxy", {})
    galaxy_extras["ckan_token"] = token
    extras["iwmgalaxy"] = galaxy_extras
    toolkit.get_action("user_patch")(context, {"id": username, "plugin_extras": extras})


def set_user_galaxy_api_key(username: str, api_key: str) -> None:
    context = _sysadmin_context()
    user = toolkit.get_action("user_show")(
        context, {"id": username, "include_plugin_extras": True}
    )
    extras = user.get("plugin_extras") or {}
    galaxy_extras = extras.get("iwmgalaxy", {})
    galaxy_extras["api_key"] = api_key
    extras["iwmgalaxy"] = galaxy_extras
    toolkit.get_action("user_patch")(context, {"id": username, "plugin_extras": extras})


def user_can_export(pkg_dict: dict) -> bool:
    username = toolkit.c.user
    if not username:
        return False
    owner_org = pkg_dict.get("owner_org")
    if not owner_org:
        return False
    try:
        members = toolkit.get_action("member_list")(
            {"ignore_auth": True},
            {"id": owner_org, "object_type": "user", "capacity": "admin"},
        )
        admin_ids = {m[0] for m in members}

        members_editor = toolkit.get_action("member_list")(
            {"ignore_auth": True},
            {"id": owner_org, "object_type": "user", "capacity": "editor"},
        )
        editor_ids = {m[0] for m in members_editor}

        user = toolkit.get_action("user_show")(
            {"ignore_auth": True}, {"id": username}
        )
        user_id = user["id"]
        return user_id in admin_ids or user_id in editor_ids
    except Exception:
        return False
