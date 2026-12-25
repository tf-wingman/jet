"""Bounded, read-only Git review. This also runs on SSH hosts with stock Python 3."""

import json
import os
import select
import subprocess
import sys
import time

LIMIT = 96 * 1024


def read(workspace):
    if not os.path.isabs(workspace):
        return {"error": "Choose a thread with a workspace."}
    end = time.monotonic() + 8
    truncated = False

    def git(*args):
        nonlocal truncated
        command = [
            "git",
            "--no-pager",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "color.ui=false",
            "-C",
            workspace,
            *args,
        ]
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
        with subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child:
            data = bytearray()
            try:
                while len(data) <= LIMIT:
                    if not select.select([child.stdout], [], [], max(0, end - time.monotonic()))[0]:
                        raise TimeoutError
                    chunk = os.read(child.stdout.fileno(), 16384)
                    if not chunk:
                        if child.wait(timeout=max(0, end - time.monotonic())):
                            raise ValueError
                        return data.decode("utf-8", "replace")
                    data.extend(chunk)
                truncated = True
                return data[:LIMIT].decode("utf-8", "replace")
            finally:
                if child.poll() is None:
                    child.kill()

    try:
        prefix = git("rev-parse", "--show-prefix").rstrip("\n")
        status = git(
            "status",
            "--porcelain=v1",
            "-z",
            "--branch",
            "--no-renames",
            "--untracked-files=all",
            "--ignore-submodules=all",
            "--",
            ".",
        )
        header, *entries = status.split("\0")[:-1]
        files = []
        for entry in entries:
            if len(files) >= 500:
                truncated = True
                break
            if entry[3:].startswith(prefix):
                files.append({"status": entry[:2], "path": entry[3 + len(prefix) :]})

        def diff(*options):
            return git(
                "diff",
                *options,
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--no-renames",
                "--ignore-submodules=all",
                "--relative",
                "--",
                ".",
            )

        return {
            "branch": header[3:],
            "files": files,
            "staged": diff("--cached") if files else "",
            "unstaged": diff() if files else "",
            "truncated": truncated,
        }
    except FileNotFoundError:
        return {"error": "Git or the thread workspace is unavailable on this host."}
    except (TimeoutError, subprocess.TimeoutExpired):
        return {"error": "Git took too long. Try refreshing changes."}
    except (OSError, ValueError):
        return {"error": "No readable Git repository in this workspace."}


if __name__ == "__main__":
    print(json.dumps(read(sys.argv[1])))
