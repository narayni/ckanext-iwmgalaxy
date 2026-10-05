from __future__ import annotations

import logging

from flask import Blueprint, jsonify, redirect, request, url_for
import ckan.plugins.toolkit as toolkit

from ckanext.iwmgalaxy import helpers
from ckanext.iwmgalaxy.galaxy import GalaxySession

log = logging.getLogger(__name__)

blueprint = Blueprint("iwmgalaxy", __name__)


def _get_user_session() -> GalaxySession | None:
    """
    Build GalaxySession using current user's stored API key.
    Returns None and flashes error if no key is configured.
    """
    username = toolkit.c.user
    api_key = helpers.get_user_galaxy_api_key(username)
    if not api_key:
        toolkit.h.flash_error(
            toolkit._(
                "No Galaxy API key set. "
                "Please configure your key before using Galaxy features."
            )
        )
        return None
    return GalaxySession(api_key=api_key)


# ── Galaxy API key management ─────────────────────────────────────────────────

@blueprint.route("/user/galaxy-apikey", methods=["GET"])
def galaxy_apikey_get():
    """Show form for user to enter/update their Galaxy API key."""
    if not toolkit.c.user:
        return redirect(url_for("user.login"))

    current_key = helpers.get_user_galaxy_api_key(toolkit.c.user)
    galaxy_url  = helpers.get_galaxy_url()

    return toolkit.render(
        "user/galaxy_apikey.html",
        extra_vars={
            "has_key":   bool(current_key),
            "galaxy_url": galaxy_url,
        },
    )


@blueprint.route("/user/galaxy-apikey", methods=["POST"])
def galaxy_apikey_post():
    """Save the user's Galaxy API key."""
    if not toolkit.c.user:
        return redirect(url_for("user.login"))

    api_key = request.form.get("galaxy_api_key", "").strip()
    if not api_key:
        toolkit.h.flash_error(toolkit._("API key cannot be empty."))
        return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))

    # Validate key against Galaxy before saving
    try:
        session = GalaxySession(api_key=api_key)
        if not session.check_connection():
            toolkit.h.flash_error(
                toolkit._("Could not connect to Galaxy with that API key. Check key and Galaxy URL.")
            )
            return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))
    except Exception as exc:
        toolkit.h.flash_error(toolkit._("Galaxy connection error: {}").format(str(exc)))
        return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))

    try:
        helpers.set_user_galaxy_api_key(toolkit.c.user, api_key)
    except Exception as exc:
        log.exception("Failed to save Galaxy API key for user %s", toolkit.c.user)
        toolkit.h.flash_error(toolkit._("Could not save API key: {}").format(str(exc)))
        return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))

    toolkit.h.flash_success(toolkit._("Galaxy API key saved."))
    return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))


@blueprint.route("/user/galaxy-apikey/delete", methods=["POST"])
def galaxy_apikey_delete():
    """Remove the user's stored Galaxy API key."""
    if not toolkit.c.user:
        return redirect(url_for("user.login"))
    try:
        helpers.set_user_galaxy_api_key(toolkit.c.user, "")
        toolkit.h.flash_success(toolkit._("Galaxy API key removed."))
    except Exception as exc:
        toolkit.h.flash_error(str(exc))
    return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))


# ── Export: CKAN dataset → Galaxy history ─────────────────────────────────────

@blueprint.route("/dataset/<id>/export_to_galaxy", methods=["POST"])
def export_to_galaxy(id: str):
    """
    Export a CKAN dataset's resources to a new Galaxy history.
    Uses the current user's personal Galaxy API key.
    """
    try:
        context = {"user": toolkit.c.user, "auth_user_obj": toolkit.c.userobj}
        pkg = toolkit.get_action("package_show")(context, {"id": id})
    except toolkit.ObjectNotFound:
        toolkit.abort(404, toolkit._("Dataset not found"))
    except toolkit.NotAuthorized:
        toolkit.abort(403, toolkit._("Not authorized"))

    if not helpers.is_galaxy_org(pkg.get("owner_org", "")):
        toolkit.h.flash_error(
            toolkit._("This dataset does not belong to a Galaxy-enabled organisation.")
        )
        return redirect(url_for("dataset.read", id=id))

    if not helpers.user_can_export(pkg):
        toolkit.abort(403, toolkit._("Only org admins/editors may export to Galaxy."))

    session = _get_user_session()
    if session is None:
        return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))

    resources = [r for r in pkg.get("resources", []) if r.get("url")]
    if not resources:
        toolkit.h.flash_error(toolkit._("No resources with URLs found to export."))
        return redirect(url_for("dataset.read", id=id))

    try:
        history_name = pkg.get("title") or pkg.get("name", "CKAN dataset")
        annotation   = pkg.get("notes", "").strip()
        history      = session.create_history(history_name, annotation)
        history_id   = history["id"]

        items = [
            {"url": r["url"], "name": r.get("name") or r.get("url", "resource")}
            for r in resources
        ]
        session.fetch_urls_to_history(history_id, items)
        galaxy_history_url = session.history_ui_url(history_id)
    except Exception as exc:
        log.exception("Export to Galaxy failed for dataset %s", id)
        toolkit.h.flash_error(toolkit._("Export to Galaxy failed: {}").format(str(exc)))
        return redirect(url_for("dataset.read", id=id))

    existing_extras = [
        e for e in pkg.get("extras", [])
        if e.get("key") not in ("galaxy_history_id", "galaxy_history_url")
    ]
    existing_extras.append({"key": "galaxy_history_id",  "value": history_id})
    existing_extras.append({"key": "galaxy_history_url", "value": galaxy_history_url})

    try:
        toolkit.get_action("package_patch")(
            {"user": toolkit.c.user},
            {"id": pkg["id"], "extras": existing_extras},
        )
    except Exception as exc:
        log.exception("Failed to update CKAN extras after Galaxy export for %s", id)
        toolkit.h.flash_error(
            toolkit._("Exported to Galaxy but could not update CKAN status: {}").format(str(exc))
        )
        return redirect(url_for("dataset.read", id=id))

    toolkit.h.flash_success(toolkit._("Dataset exported to Galaxy history successfully."))
    return redirect(url_for("dataset.read", id=id))


# ── Import: Galaxy history → CKAN resources ───────────────────────────────────

@blueprint.route("/dataset/<id>/import_from_galaxy", methods=["POST"])
def import_from_galaxy(id: str):
    """
    Import datasets from a Galaxy history into an existing CKAN dataset as resources.
    Expects form field `galaxy_history_id`. Uses current user's Galaxy API key.
    """
    try:
        context = {"user": toolkit.c.user, "auth_user_obj": toolkit.c.userobj}
        pkg = toolkit.get_action("package_show")(context, {"id": id})
    except toolkit.ObjectNotFound:
        toolkit.abort(404, toolkit._("Dataset not found"))
    except toolkit.NotAuthorized:
        toolkit.abort(403, toolkit._("Not authorized"))

    if not helpers.is_galaxy_org(pkg.get("owner_org", "")):
        toolkit.h.flash_error(
            toolkit._("This dataset does not belong to a Galaxy-enabled organisation.")
        )
        return redirect(url_for("dataset.read", id=id))

    if not helpers.user_can_export(pkg):
        toolkit.abort(403, toolkit._("Only org admins/editors may import from Galaxy."))

    session = _get_user_session()
    if session is None:
        return redirect(url_for("iwmgalaxy.galaxy_apikey_get"))

    history_id = request.form.get("galaxy_history_id", "").strip()
    if not history_id:
        toolkit.h.flash_error(toolkit._("Galaxy history ID is required."))
        return redirect(url_for("dataset.read", id=id))

    try:
        datasets = session.list_history_datasets(history_id)
    except Exception as exc:
        log.exception("Failed to list Galaxy history %s", history_id)
        toolkit.h.flash_error(
            toolkit._("Could not access Galaxy history: {}").format(str(exc))
        )
        return redirect(url_for("dataset.read", id=id))

    if not datasets:
        toolkit.h.flash_error(toolkit._("Galaxy history is empty or not found."))
        return redirect(url_for("dataset.read", id=id))

    created = 0
    errors  = 0
    for ds in datasets:
        ds_id   = ds.get("id", "")
        ds_name = ds.get("name", ds_id)
        ds_ext  = ds.get("extension", "")
        if ds.get("deleted") or ds.get("purged"):
            continue
        download_url = session.dataset_download_url(ds_id)
        try:
            toolkit.get_action("resource_create")(
                {"user": toolkit.c.user},
                {
                    "package_id":  pkg["id"],
                    "url":         download_url,
                    "name":        ds_name,
                    "format":      ds_ext.upper() if ds_ext else "",
                    "description": f"Imported from Galaxy history {history_id}",
                },
            )
            created += 1
        except Exception as exc:
            log.warning("Failed to create resource for Galaxy dataset %s: %s", ds_id, exc)
            errors += 1

    if created:
        toolkit.h.flash_success(
            toolkit._("{} resource(s) imported from Galaxy.").format(created)
        )
    if errors:
        toolkit.h.flash_error(
            toolkit._("{} resource(s) could not be imported.").format(errors)
        )

    return redirect(url_for("dataset.read", id=id))


# ── Galaxy history list (AJAX) ────────────────────────────────────────────────

@blueprint.route("/galaxy/histories")
def galaxy_histories():
    """Return JSON list of current user's Galaxy histories."""
    if not toolkit.c.user:
        return jsonify({"error": "not_authenticated"}), 403

    session = _get_user_session()
    if session is None:
        return jsonify({"error": "no_api_key"}), 403

    try:
        histories = session.list_histories()
        return jsonify([{"id": h["id"], "name": h["name"]} for h in histories])
    except Exception as exc:
        log.debug("Failed to fetch Galaxy histories", exc_info=True)
        return jsonify({"error": str(exc)}), 500


def get_blueprint() -> Blueprint:
    return blueprint
