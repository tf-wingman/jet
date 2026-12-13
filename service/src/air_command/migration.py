"""Import explicit legacy connection settings and native appearance preferences."""

import hashlib
import json
import os
import tomllib
from pathlib import Path
from uuid import UUID

import httpx

from .state import data_directory


def settings(config: Path, profile: str):
    data = tomllib.loads(config.read_text()).get("profiles", {}).get(profile)
    if data is None:
        raise ValueError("The selected Wingman client profile does not exist.")
    terminal = config.with_suffix(".coding-terminal.toml")
    preferences = {}
    if terminal.is_file():
        preferences = (
            tomllib.loads(terminal.read_text())
            .get("profiles", {})
            .get(profile, {})
            .get("hangar", {})
        )
    hangar = data.get("hangar", {})
    url = preferences.get("url") or hangar.get("url")
    if not url:
        raise ValueError("The selected Wingman profile has no Hangar API endpoint.")
    return {
        "label": f"Wingman · {profile}",
        "hangar": url,
        "formation": data.get("formation", {}).get("url"),
        "file_store": data.get("file_store", {}).get("url"),
        "ca_file": preferences.get("ca_file") or hangar.get("ca_file"),
    }, preferences


def write_missing(path: Path, contents: str):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w") as file:
        file.write(contents)
    return True


def import_profile(client: httpx.Client, config: Path, profile: str, *, preview=False):
    request, preferences = settings(config, profile)
    probe = client.post("/api/v1/clusters/probe", json=request).raise_for_status().json()
    records = (
        client.get("/api/v1/clusters?include_inactive=true").raise_for_status().json()["items"]
    )
    match = next((record for record in records if record["identity"] == probe["identity"]), None)
    if preview:
        return {"verified": probe["label"], "saved_as": match and match["label"]}
    saved = match or client.post("/api/v1/clusters", json=request).raise_for_status().json()
    if match and request["hangar"].rstrip("/") not in match.get("legacy_endpoints", ()):
        saved = (
            client.post(f"/api/v1/clusters/{match['id']}/legacy-endpoints", json=request)
            .raise_for_status()
            .json()
        )
    public = f"cluster:{saved['id']}"
    preferences_path = data_directory("XDG_CONFIG_HOME", ".config")
    grouped = "[profiles.default.hangar]\nurl = " + json.dumps(public) + "\n"
    destination = preferences_path / "wingman-import.toml"
    imported = write_missing(destination, grouped)
    explicit_legacy = config.with_suffix(".coding-terminal.coding-threads")
    old_key = request["hangar"].rstrip("/") + "/#" + saved["identity"]
    legacy_selection = explicit_legacy / hashlib.sha256(old_key.encode()).hexdigest()
    selector = destination.with_suffix(".coding-terminal.coding-threads")
    new_url = f"http://localhost/api/v1/clusters/{saved['id']}/hangar/"
    if legacy_selection.is_file():
        old_id = str(UUID(legacy_selection.read_text().strip()))
        digest = hashlib.sha256(f"{new_url}#{saved['identity']}".encode()).hexdigest()
        write_missing(selector / digest, old_id + "\n")
    desktop_theme = config.with_name("coding-desktop-theme")
    if desktop_theme.is_file():
        write_missing(preferences_path / desktop_theme.name, desktop_theme.read_text())
    deployment = saved.get("deployment") or probe.get("deployment")
    if deployment:
        desktop_selection = config.with_name(f"coding-desktop-thread-{UUID(deployment)}")
        if desktop_selection.is_file():
            thread = str(UUID(desktop_selection.read_text().strip()))
            write_missing(preferences_path / desktop_selection.name, thread + "\n")
    for key in ("theme", "mouse", "motion"):
        value = preferences.get(key)
        if isinstance(value, (bool, str)):
            grouped += f"{key} = {json.dumps(value)}\n"
    write_missing(destination.with_suffix(".coding-terminal.toml"), grouped)
    return {"saved_as": saved["label"], "profile": str(destination), "created_profile": imported}
