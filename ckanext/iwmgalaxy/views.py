import io
import json
import logging
import requests as _requests
from flask import Blueprint, request, redirect

log = logging.getLogger(__name__)
from ckan.plugins import toolkit
from . import helpers
from .galaxy import GalaxySession

iwmgalaxy = Blueprint("iwmgalaxy", __name__)


def _get_user_session():
    username = toolkit.c.user
    api_key = helpers.get_user_galaxy_api_key(username)
    if not api_key:
        toolkit.h.flash_error(
            toolkit._("No Galaxy API key set. Configure at /galaxy/apikey.")
        )
        return None
    return GalaxySession(api_key=api_key)


# ── Key management ──────────────────────────────────────────────────────────

@iwmgalaxy.route("/galaxy/apikey", methods=["GET"])
def galaxy_apikey_show():
    if not toolkit.c.user:
        toolkit.abort(403, toolkit._("Login required"))
    has_key = helpers.current_user_has_galaxy_key()
    has_ckan_token = bool(helpers.get_user_ckan_token(toolkit.c.user))
    galaxy_url = helpers.get_galaxy_url()
    return toolkit.render(
        "user/galaxy_apikey.html",
        extra_vars={"has_key": has_key, "has_ckan_token": has_ckan_token, "galaxy_url": galaxy_url},
    )


@iwmgalaxy.route("/galaxy/apikey", methods=["POST"])
def galaxy_apikey_save():
    if not toolkit.c.user:
        toolkit.abort(403, toolkit._("Login required"))
    api_key = request.form.get("galaxy_api_key", "").strip()
    if api_key:
        session = GalaxySession(api_key=api_key)
        if not session.check_connection():
            toolkit.h.flash_error(
                toolkit._("Could not validate Galaxy API key. Check the key and Galaxy URL.")
            )
            return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))
        helpers.set_user_galaxy_api_key(toolkit.c.user, api_key)
    elif not helpers.current_user_has_galaxy_key():
        toolkit.h.flash_error(toolkit._("Galaxy API key cannot be empty."))
        return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))
    ckan_token = request.form.get("ckan_api_token", "").strip()
    if ckan_token:
        helpers.set_user_ckan_token(toolkit.c.user, ckan_token)
    toolkit.h.flash_success(toolkit._("Settings saved."))
    return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))


@iwmgalaxy.route("/galaxy/apikey/delete", methods=["POST"])
def galaxy_apikey_delete():
    if not toolkit.c.user:
        toolkit.abort(403, toolkit._("Login required"))
    helpers.set_user_galaxy_api_key(toolkit.c.user, "")
    toolkit.h.flash_success(toolkit._("Galaxy API key removed."))
    return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))


# ── Export ───────────────────────────────────────────────────────────────────

@iwmgalaxy.route("/dataset/<id>/export_to_galaxy", methods=["POST"])
def export_to_galaxy(id):
    if not toolkit.c.user:
        toolkit.abort(403, toolkit._("Login required"))

    context = {"user": toolkit.c.user}
    try:
        pkg = toolkit.get_action("package_show")(context, {"id": id})
    except toolkit.ObjectNotFound:
        toolkit.abort(404)

    if not helpers.is_galaxy_org(pkg.get("owner_org", "")):
        toolkit.abort(403, toolkit._("Not a Galaxy organisation."))
    if not helpers.user_can_export(pkg):
        toolkit.abort(403, toolkit._("Only org admins and editors can export."))

    session = _get_user_session()
    if session is None:
        return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))

    resources = [
        r for r in pkg.get("resources", [])
        if r.get("url")
        and "fuseki/sparql" not in r.get("url", "")
        and r.get("format", "").upper() not in ("SPARQL", "API/SPARQL")
    ]
    if not resources:
        toolkit.h.flash_error(toolkit._("No resources with URLs to export."))
        return redirect(toolkit.url_for("dataset.read", id=id))

    try:
        extras = {e["key"]: e["value"] for e in pkg.get("extras", [])}
        existing_history_id = extras.get("galaxy_history_id", "").strip()

        if existing_history_id:
            try:
                h = session.get_history(existing_history_id)
                if h.get("deleted") or h.get("purged"):
                    raise ValueError("history deleted")
                history_id = existing_history_id
            except Exception:
                # History gone or deleted on Galaxy side — create new one
                history = session.create_history(
                    name=pkg.get("title") or pkg["name"],
                    annotation=pkg.get("notes", ""),
                )
                history_id = history["id"]
        else:
            history = session.create_history(
                name=pkg.get("title") or pkg["name"],
                annotation=pkg.get("notes", ""),
            )
            history_id = history["id"]

        ckan_token = helpers.get_user_ckan_token(toolkit.c.user)
        auth_headers = {"Authorization": ckan_token} if ckan_token else {}

        # Skip resources already present in the history (avoid duplicates on re-export)
        existing_names = set()
        if existing_history_id and history_id == existing_history_id:
            try:
                existing_ds = session.list_history_datasets(history_id)
                existing_names = {ds["name"] for ds in existing_ds if not ds.get("deleted")}
            except Exception:
                pass

        is_private = pkg.get("private", False)
        exported = 0
        skipped = 0
        for r in resources:
            name = r.get("name") or r["url"]
            if name in existing_names:
                skipped += 1
                continue
            if is_private and auth_headers:
                # Private dataset: Galaxy cannot fetch SSO-protected URLs.
                # Download server-side and upload via paste (text) only.
                resp = _requests.get(r["url"], headers=auth_headers, timeout=120)
                resp.raise_for_status()
                session.upload_file_to_history(history_id, io.BytesIO(resp.content), name)
                exported += 1
            else:
                # Public dataset: let Galaxy fetch URL directly (works for all types).
                session.fetch_urls_to_history(history_id, [{"url": r["url"], "name": name}])
                exported += 1

        # Export dataset metadata as JSON (electrospinning only)
        if pkg.get("type") == "electrospinning":
            _SKIP_FIELDS = {
                "id", "type", "name", "state", "private", "revision_id",
                "metadata_created", "metadata_modified", "creator_user_id",
                "license_url", "isopen", "num_tags", "num_resources",
                "resources", "relationships_as_subject", "relationships_as_object",
                "organization", "groups", "extras", "tracking_summary", "url",
                "version", "owner_org",
            }
            metadata = {}
            # Include organization name
            if pkg.get("organization"):
                metadata["organization"] = pkg["organization"].get("title") or pkg["organization"].get("name", "")
            # Include tags
            tags = [t["name"] for t in pkg.get("tags", [])]
            if tags:
                metadata["keywords"] = tags
            # Include all other non-empty non-skipped fields
            for k, v in pkg.items():
                if k in _SKIP_FIELDS:
                    continue
                if v is None or v == "" or v == [] or v == {}:
                    continue
                metadata[k] = v

            metadata_name = "{}_metadata.json".format(pkg["name"])
            # Delete existing metadata file in history if present
            metadata_existed = False
            try:
                all_ds = session.list_history_datasets(history_id)
                for ds in all_ds:
                    if ds.get("name") == metadata_name and not ds.get("deleted"):
                        session.delete_history_dataset(history_id, ds["id"])
                        metadata_existed = True
                        break
            except Exception:
                pass
            metadata_bytes = io.BytesIO(json.dumps(metadata, indent=2, ensure_ascii=False).encode("utf-8"))
            session.upload_file_to_history(history_id, metadata_bytes, metadata_name, file_type="json")
            metadata_action = "updated" if metadata_existed else "exported"

        history_url = session.history_ui_url(history_id)

        extras["galaxy_history_id"] = history_id
        extras["galaxy_history_url"] = history_url
        extras_list = [{"key": k, "value": v} for k, v in extras.items()]

        toolkit.get_action("package_patch")(context, {"id": id, "extras": extras_list})
        meta_msg = " Metadata JSON {}.".format(metadata_action) if pkg.get("type") == "electrospinning" else ""
        if exported:
            msg = "Exported {} resource(s) to Galaxy.{} History: {}".format(exported, meta_msg, history_url)
            if skipped:
                msg += " ({} already present, skipped)".format(skipped)
            toolkit.h.flash_success(toolkit._(msg))
        else:
            toolkit.h.flash_success(toolkit._("All resources already in Galaxy history.{} History: {}".format(meta_msg, history_url)))
    except Exception as exc:
        toolkit.h.flash_error(toolkit._("Galaxy export failed: {}".format(str(exc))))

    return redirect(toolkit.url_for("dataset.read", id=id))


# ── Import ───────────────────────────────────────────────────────────────────

@iwmgalaxy.route("/dataset/<id>/import_from_galaxy", methods=["POST"])
def import_from_galaxy(id):
    if not toolkit.c.user:
        toolkit.abort(403, toolkit._("Login required"))

    context = {"user": toolkit.c.user}
    try:
        pkg = toolkit.get_action("package_show")(context, {"id": id})
    except toolkit.ObjectNotFound:
        toolkit.abort(404)

    if not helpers.is_galaxy_org(pkg.get("owner_org", "")):
        toolkit.abort(403, toolkit._("Not a Galaxy organisation."))
    if not helpers.user_can_export(pkg):
        toolkit.abort(403, toolkit._("Only org admins and editors can import."))

    session = _get_user_session()
    if session is None:
        return redirect(toolkit.url_for("iwmgalaxy.galaxy_apikey_show"))

    galaxy_history_id = request.form.get("galaxy_history_id", "").strip()
    if not galaxy_history_id:
        toolkit.h.flash_error(toolkit._("Galaxy history ID is required."))
        return redirect(toolkit.url_for("dataset.read", id=id))

    try:
        datasets = session.list_history_datasets(galaxy_history_id)
    except Exception as exc:
        toolkit.h.flash_error(toolkit._("Could not list Galaxy history: {}".format(str(exc))))
        return redirect(toolkit.url_for("dataset.read", id=id))

    created = 0
    failed = 0
    for ds in datasets:
        if ds.get("deleted") or ds.get("purged"):
            continue
        try:
            ext = ds.get("extension") or ds.get("file_ext") or "data"
            url = session.dataset_download_url(ds["id"])
            toolkit.get_action("resource_create")(
                context,
                {
                    "package_id": id,
                    "name": ds.get("name", ds["id"]),
                    "url": url,
                    "format": ext.upper(),
                    "description": "Imported from Galaxy history {}".format(galaxy_history_id),
                },
            )
            created += 1
        except Exception:
            failed += 1

    if created:
        toolkit.h.flash_success(
            toolkit._("{} resource(s) imported from Galaxy.".format(created))
        )
    if failed:
        toolkit.h.flash_error(toolkit._("{} resource(s) failed to import.".format(failed)))

    return redirect(toolkit.url_for("dataset.read", id=id))


# ── AJAX ─────────────────────────────────────────────────────────────────────

@iwmgalaxy.route("/galaxy/histories", methods=["GET"])
def galaxy_histories():
    if not toolkit.c.user:
        return toolkit.abort(403)
    session = _get_user_session()
    if session is None:
        import json
        from flask import Response
        return Response(json.dumps({"error": "No API key"}), status=403, mimetype="application/json")
    try:
        histories = session.list_histories()
        result = [{"id": h["id"], "name": h["name"]} for h in histories]
    except Exception as exc:
        import json
        from flask import Response
        return Response(json.dumps({"error": str(exc)}), status=500, mimetype="application/json")
    import json
    from flask import Response
    return Response(json.dumps(result), mimetype="application/json")


def get_blueprint():
    return iwmgalaxy
