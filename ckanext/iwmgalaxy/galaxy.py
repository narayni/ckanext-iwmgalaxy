"""
Galaxy REST API client for use inside CKAN.

Field mapping — CKAN dataset → Galaxy history:

  CKAN field          Galaxy concept
  ──────────────────  ──────────────────────────────────
  title               history name / dataset name
  notes               history annotation
  resources[*].url    fetched into history as datasets
  resources[*].name   Galaxy dataset name

Import direction (Galaxy → CKAN):

  Galaxy concept      CKAN field
  ──────────────────  ──────────────────────────────────
  history.name        extras.galaxy_history_name
  dataset.name        resource.name
  dataset download    resource.url (direct download link)
  dataset.id          extras.galaxy_dataset_id
"""
from __future__ import annotations

import base64
import json
import logging
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger(__name__)

_GALAXY_URL_DEFAULT = "https://usegalaxy.org"


def _cfg(key: str, default: str = "") -> str:
    try:
        from ckan.plugins import toolkit as _t
        return _t.config.get(key, default) or default
    except Exception:
        return default


def get_galaxy_url() -> str:
    return _cfg("ckanext.iwmgalaxy.galaxy_url", _GALAXY_URL_DEFAULT).rstrip("/")


def get_api_key() -> str:
    return _cfg("ckanext.iwmgalaxy.galaxy_api_key", "")


def get_ssl_verify() -> bool:
    raw = _cfg("ckanext.iwmgalaxy.ssl_verify", "true")
    return raw.lower() not in ("false", "0", "no")


class GalaxySession:
    """Thin wrapper around requests for the Galaxy REST API."""

    def __init__(self, api_key: str = ""):
        self.base = get_galaxy_url()
        self._key  = api_key or get_api_key()
        self.s = requests.Session()
        self.s.verify = get_ssl_verify()
        self.s.headers.update({
            "Accept": "application/json",
            "x-api-key": self._key,
        })

    def _url(self, path: str) -> str:
        return f"{self.base}/api{path}"

    def check_connection(self) -> bool:
        """Return True if Galaxy is reachable and API key is valid."""
        try:
            r = self.s.get(self._url("/whoami"), timeout=10)
            if r.status_code != 200:
                return False
            data = r.json()
            # Some Galaxy instances (e.g. usegalaxy.eu) return HTTP 200 with
            # body `null` for unauthenticated requests instead of 401.
            return bool(data and data.get("id"))
        except Exception:
            return False

    # ── Histories ─────────────────────────────────────────────────────────────

    def list_histories(self) -> list:
        """Return list of history dicts [{id, name, ...}]."""
        r = self.s.get(self._url("/histories"), timeout=15)
        r.raise_for_status()
        return r.json()

    def create_history(self, name: str, annotation: str = "") -> dict:
        """Create a new history and return its dict."""
        payload: dict = {"name": name}
        r = self.s.post(self._url("/histories"),
                        json=payload, timeout=15)
        r.raise_for_status()
        history = r.json()
        if annotation:
            self._annotate_history(history["id"], annotation)
        return history

    def _annotate_history(self, history_id: str, annotation: str) -> None:
        self.s.put(
            self._url(f"/histories/{history_id}"),
            json={"annotation": annotation},
            timeout=10,
        )

    def get_history(self, history_id: str) -> dict:
        r = self.s.get(self._url(f"/histories/{history_id}"), timeout=10)
        r.raise_for_status()
        return r.json()

    # ── Datasets in a history ─────────────────────────────────────────────────

    def list_history_datasets(self, history_id: str) -> list:
        """Return list of dataset dicts inside a history."""
        r = self.s.get(
            self._url(f"/histories/{history_id}/contents"),
            params={"type": "dataset", "details": "all"},
            timeout=15,
        )
        r.raise_for_status()
        return r.json()

    def delete_history_dataset(self, history_id: str, dataset_id: str) -> None:
        """Delete a dataset from a Galaxy history."""
        r = self.s.delete(
            self._url(f"/histories/{history_id}/contents/{dataset_id}"),
            json={"purge": True},
            timeout=15,
        )
        if not r.ok:
            log.warning("Galaxy dataset delete failed %s: %s", r.status_code, r.text[:200])

    def get_dataset(self, dataset_id: str) -> dict:
        r = self.s.get(self._url(f"/datasets/{dataset_id}"), timeout=10)
        r.raise_for_status()
        return r.json()

    def dataset_download_url(self, dataset_id: str) -> str:
        """Return direct download URL for a Galaxy dataset."""
        return f"{self.base}/api/datasets/{dataset_id}/display?key={self._key}"

    # ── Upload URLs into a history (fetch API) ────────────────────────────────

    def fetch_urls_to_history(self, history_id: str, items: list[dict]) -> dict:
        """
        Upload remote URLs into a Galaxy history using the fetch API.

        items: [{"url": "...", "name": "...", "ext": "auto",
                 "http_headers": {"Authorization": "Token ..."}}]

        Returns the Galaxy job dict.
        """
        elements = []
        for item in items:
            elem = {
                "src": "url",
                "url": item["url"],
                "name": item.get("name", "dataset"),
                "ext": item.get("ext", "auto"),
            }
            if item.get("http_headers"):
                elem["http_headers"] = item["http_headers"]
            elements.append(elem)
        payload = {
            "history_id": history_id,
            "targets": [
                {
                    "destination": {"type": "hdas"},
                    "elements": elements,
                }
            ],
        }
        r = self.s.post(
            self._url("/tools/fetch"),
            json=payload,
            timeout=30,
        )
        r.raise_for_status()
        return r.json()

    def upload_file_to_history(self, history_id: str, file_obj, name: str,
                                file_type: str = "auto") -> dict:
        """
        Upload a file-like object to a Galaxy history using paste_content
        (text) or base64 data URL fallback for binary content.
        Returns the Galaxy job response dict.
        """
        content = file_obj.read() if hasattr(file_obj, "read") else file_obj
        try:
            text_content = content.decode("utf-8")
            is_binary = False
        except UnicodeDecodeError:
            is_binary = True

        if is_binary:
            # Binary file: try multipart src:files upload (correct key is files_0)
            targets = json.dumps([{
                "destination": {"type": "hdas"},
                "elements": [{
                    "src": "files",
                    "name": name,
                    "ext": file_type,
                    "dbkey": "?",
                }],
            }])
            r = self.s.post(
                self._url("/tools/fetch"),
                data={"history_id": history_id, "targets": targets},
                files={"files_0": (name, content, "application/octet-stream")},
                timeout=120,
            )
            if not r.ok:
                log.error("Galaxy binary upload failed %s: %s", r.status_code, r.text[:300])
            r.raise_for_status()
            return r.json()

        element = {
            "src": "pasted",
            "paste_content": text_content,
            "name": name,
            "ext": file_type,
            "dbkey": "?",
        }
        payload = {
            "history_id": history_id,
            "targets": [{
                "destination": {"type": "hdas"},
                "elements": [element],
            }],
        }
        r = self.s.post(self._url("/tools/fetch"), json=payload, timeout=120)
        if not r.ok:
            log.error("Galaxy fetch failed %s: %s", r.status_code, r.text[:500])
        r.raise_for_status()
        return r.json()

    # ── History URL ───────────────────────────────────────────────────────────

    def history_ui_url(self, history_id: str) -> str:
        return f"{self.base}/histories/view?id={history_id}"
