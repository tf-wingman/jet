import os

import pytest

from jet import ssh
from jet.preview import preview, render


@pytest.mark.parametrize(
    "name, language, source",
    [
        ("solve.jl", "Julia", "function square(x)\r\n  x^2\r\nend\n"),
        ("plot.R", "R", "total <- sum(c(1, 2))"),
        ("main.zig", "Zig", "pub fn main() void {}"),
        ("family.pl", "Prolog", "parent(X,Y) :- mother(X,Y)."),
        ("main.rs", "Rust", "fn main() {}"),
        ("ui.tsx", "TSX", "const App = () => <p>Hello</p>"),
    ],
)
def test_highlighting_preserves_file_contents(name, language, source):
    result = render(name, source)
    assert result["language"] == language
    assert len({role for role, _ in result["tokens"] if role}) >= 2
    assert "".join(t for _, t in result["tokens"]) == source


@pytest.mark.asyncio
async def test_read_only_workspace_files(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside").write_text("private")
    (root / "link").symlink_to(tmp_path / "outside")
    (root / "dir").symlink_to(tmp_path, target_is_directory=True)
    (root / "big").write_bytes(b"a" * (256 * 1024 + 1))
    (root / "binary").write_bytes(b"a\x00b")
    os.mkfifo(root / "pipe")
    for name in (
        "link",
        "dir/outside",
        "../outside",
        str(tmp_path / "outside"),
        "big",
        "binary",
        "pipe",
        ".",
        "missing",
        "bad\n",
    ):
        with pytest.raises(ValueError):
            await preview(None, str(root), name)
    (root / "empty").touch()
    assert (await preview(None, str(root), str(root / "empty")))["path"] == "empty"


@pytest.mark.asyncio
async def test_remote_preview_with_shell_metacharacters(tmp_path, monkeypatch):
    command = ssh.command

    async def remote(alias, script):
        assert alias == "selected"
        return await command(None, script)

    monkeypatch.setattr(ssh, "command", remote)
    name = "a '$(exit 1)'.md"
    (tmp_path / name).write_text("# Hello")
    view = await preview("selected", str(tmp_path), name)
    assert view["path"] == name and view["kind"] == "markdown"


def test_html_has_no_active_content_or_navigation():
    result = render(
        "doc.html",
        '<meta http-equiv=refresh content="1;url=/bad"><style>h1{color:red}</style>'
        '<script>alert(1)</script><h1 onclick="bad()">Heading</h1>'
        '<a href="/bad">link</a><img src="//bad"><iframe src="/bad"></iframe>',
    )
    assert result["kind"] == "html"
    assert "default-src 'none'" in result["html"]
    assert "h1{color:red}" in result["html"]
    assert "<h1>Heading</h1>" in result["html"]
    assert "# Heading" in result["reader"]
    for text in ("alert", "refresh", "bad", "onclick", "iframe"):
        assert text not in result["html"] + result["reader"]
