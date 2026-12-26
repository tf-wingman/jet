import json
import shutil
import subprocess
import sys

from jet.tools import gateway
from jet.tools.library import Server


def invoke(root, tool, data=""):
    script = root / "gateway.py"
    shutil.copyfile(gateway.__file__, script)
    profile = {"tools": [Server(**tool).model_dump()] if tool else []}
    (root / "profile.json").write_text(json.dumps(profile))
    return subprocess.run(
        [sys.executable, "-I", "-S", str(script), "docs"],
        input=data,
        check=False,
        text=True,
        capture_output=True,
        timeout=5,
    )


def test_stdio_gateway_preserves_argv_and_binds_only_selected_secrets(tmp_path):
    secrets = tmp_path / "credentials"
    secrets.mkdir()
    value = secrets / "token"
    value.write_text("private")
    value.chmod(0o600)
    program = """
import os, sys
assert os.environ["TEST_KEY"] == "private"
assert sys.argv[1:] == ["$TEST_KEY", "two words"]
print(sys.stdin.readline().strip())
"""
    tool = {
        "name": "docs",
        "kind": "mcp",
        "env": {"TEST_KEY": "token"},
        "argv": [sys.executable, "-c", program, "$TEST_KEY", "two words"],
    }
    result = invoke(tmp_path, tool, '{"id":1}\n')
    assert result.returncode == 0 and result.stdout == '{"id":1}\n'
    assert "private" not in result.stderr
    value.chmod(0o644)
    assert invoke(tmp_path, tool).returncode != 0
    value.unlink()
    assert invoke(tmp_path, tool).returncode != 0
    assert invoke(tmp_path, None).returncode != 0
