"""Start the app's local service on demand and open its web interface."""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from jet.state import data_directory

RESOURCES = Path(__file__).resolve().parent


def socket_path():
    if override := os.environ.get("JET_SOCKET"):
        return Path(override)
    state = data_directory("XDG_STATE_HOME", ".local/state")
    return Path(os.environ.get("XDG_RUNTIME_DIR", state)) / "jet/service.sock"


def native_client():
    return httpx.Client(
        transport=httpx.HTTPTransport(uds=str(socket_path())),
        base_url="http://localhost",
        timeout=1,
        trust_env=False,
    )


def is_running(client):
    try:
        response = client.get("/api/v1/meta")
    except httpx.TransportError:
        return False
    response.raise_for_status()
    metadata = response.json()
    if metadata.get("service") != "jet" or metadata.get("api_major") != 1:
        raise RuntimeError("The local socket belongs to an incompatible service.")
    return True


def ensure_service():
    """Return the child when starting a service; reuse an existing service otherwise."""
    with native_client() as client:
        if is_running(client):
            return None
        if os.environ.get("JET_SOCKET"):
            raise RuntimeError(
                "Cannot reach the externally managed service selected by JET_SOCKET."
            )
        state = data_directory("XDG_STATE_HOME", ".local/state")
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        log_path = state / "desktop-service.log"
        with os.fdopen(
            os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab"
        ) as log:
            process = subprocess.Popen(
                [
                    str(RESOURCES / "lib/jet/runtime/bin/python3.14"),
                    "-I",
                    "-B",
                    "-m",
                    "jet.server",
                    "serve",
                    "--socket",
                    str(socket_path()),
                    "--web",
                    str(RESOURCES / "lib/jet/web"),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                cwd=state,
            )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if is_running(client):
                return process
            if process.poll() is not None:
                raise RuntimeError(f"Jet could not start. See {log_path}.")
            time.sleep(0.1)
        process.terminate()
        raise RuntimeError(f"Jet took too long to start. See {log_path}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ensure-service", action="store_true", help="Start without opening a browser."
    )
    args = parser.parse_args()
    try:
        ensure_service()
        if not args.ensure_service:
            with native_client() as client:
                response = client.post("/api/v1/login").raise_for_status()
                subprocess.run(["/usr/bin/open", response.json()["url"]], check=True)
    except (
        OSError,
        RuntimeError,
        httpx.HTTPError,
        subprocess.SubprocessError,
    ) as error:
        print(str(error), file=sys.stderr)
        if not args.ensure_service:
            subprocess.run(
                [
                    "/usr/bin/osascript",
                    "-e",
                    'on run argv\ndisplay alert "Jet could not start" message (item 1 of argv)\nend run',
                    str(error),
                ],
                check=False,
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
