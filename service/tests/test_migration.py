import httpx

from air_command.migration import import_profile


def test_import_reuses_verified_cluster_and_preserves_user_edits(tmp_path, monkeypatch):
    old = tmp_path / "old" / "clients.toml"
    old.parent.mkdir()
    old.write_text('[profiles.default.hangar]\nurl = "https://hangar.example/api/v1"\n')
    old.with_suffix(".coding-terminal.toml").write_text(
        '[profiles.default.hangar]\ntheme = "solarized-dark"\n'
    )
    selection = "coding-desktop-thread-018fffff-0000-7000-a000-000000000001"
    thread = "018fffff-0000-7000-a000-000000000002"
    old.with_name(selection).write_text(thread)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "configuration"))
    existing = {
        "id": "01a24ebf-ca32-76ac-99e1-810c2e608072",
        "identity": "cluster",
        "label": "Existing cluster",
        "legacy_endpoints": ["https://hangar.example/api/v1"],
        "deployment": "018fffff-0000-7000-a000-000000000001",
    }
    operations = []

    def handler(request):
        operations.append((request.method, request.url.path))
        if request.url.path.endswith("/probe"):
            return httpx.Response(200, json={"identity": "cluster", "label": "Imported"})
        return httpx.Response(200, json={"items": [existing]})

    with httpx.Client(
        base_url="http://localhost", transport=httpx.MockTransport(handler)
    ) as client:
        preview = import_profile(client, old, "default", preview=True)
        assert preview["saved_as"] == existing["label"]
        directory = tmp_path / "configuration" / "air-command"
        assert not directory.exists()
        result = import_profile(client, old, "default")
        assert result["created_profile"]
        imported = directory / "wingman-import.coding-terminal.toml"
        assert "solarized-dark" in imported.read_text()
        assert (directory / selection).read_text().strip() == thread
        imported.write_text("user edit")
        assert not import_profile(client, old, "default")["created_profile"]
        assert imported.read_text() == "user edit"
    assert ("POST", "/api/v1/clusters") not in operations
