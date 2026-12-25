import subprocess

import pytest

from jet import git_reader, ssh


def git(root, *args):
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(root),
            *args,
        ],
        capture_output=True,
        check=True,
    )


@pytest.mark.asyncio
async def test_review_stays_in_thread_workspace_and_keeps_index(tmp_path, monkeypatch):
    workspace = tmp_path / "ui '$(exit 1)'"
    workspace.mkdir()
    git(tmp_path, "init", "-b", "feature/panel")
    path = workspace / "file name.rs"
    path.write_text("original\n")
    (tmp_path / "other").write_text("outside\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "first")
    assert not git_reader.read(str(workspace))["files"]
    (tmp_path / "other").write_text("keep this private\n")
    path.write_text("staged\n")
    git(workspace, "add", ".")
    path.write_text("unstaged\n")
    (workspace / "-new.md").write_text("untracked content\n")
    index = tmp_path / ".git" / "index"
    before = index.read_bytes()
    review = git_reader.read(str(workspace))
    assert review["branch"] == "feature/panel"
    assert {entry["path"]: entry["status"] for entry in review["files"]} == {
        "file name.rs": "MM",
        "-new.md": "??",
    }
    assert "-original\n+staged" in review["staged"]
    assert "-staged\n+unstaged" in review["unstaged"]
    assert "private" not in str(review) and "untracked content" not in str(review)
    assert not review["truncated"]
    command = ssh.command

    async def remote(alias, script):
        assert alias == "test"
        return await command(None, script)

    monkeypatch.setattr(ssh, "command", remote)
    assert await ssh.reader("test", git_reader, str(workspace)) == review
    assert index.read_bytes() == before


def test_review_handles_unborn_branch_binary_and_large_changes(tmp_path):
    assert "error" in git_reader.read(str(tmp_path))
    assert "error" in git_reader.read("")
    git(tmp_path, "init", "-b", "initial")
    (tmp_path / "first").write_bytes(b"\x00binary data")
    git(tmp_path, "add", "first")
    review = git_reader.read(str(tmp_path))
    assert "initial" in review["branch"]
    assert review["files"] == [{"status": "A ", "path": "first"}]
    assert "Binary files" in review["staged"]
    (tmp_path / "long").write_text("hello\n" * 60000)
    git(tmp_path, "add", "long")
    review = git_reader.read(str(tmp_path))
    assert review["truncated"] and len(review["staged"]) == git_reader.LIMIT
