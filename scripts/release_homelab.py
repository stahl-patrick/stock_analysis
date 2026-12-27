"""Build and promote Stock Analysis images on the LAN Docker VM via Portainer."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any, BinaryIO, Iterator, Literal
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
HOST = "192.168.1.30"
CERT_SHA256 = "3da491e280aa57da628a051a7f05f0fc87aa40c452bbe1ca82861d6e93d8fa6b"
UNLOCK_HINT = "Run `seahorse` in your WSL terminal, unlock the `home_lab` keyring, then retry."
REPOS = {"app": "stock-analysis-app", "jobs": "stock-analysis"}
APP = REPOS["app"]
SCHEDULED = "stock-analysis:scheduled"
DATA_ROOT = "/mnt/app-data/stock-analysis"
REVISION_LABEL = "org.opencontainers.image.revision"
Target = Literal["app", "jobs"]


class ReleaseError(RuntimeError):
    pass


def portainer_token() -> str:
    try:
        import gi
    except ImportError as exc:
        raise ReleaseError("Run this script with WSL /usr/bin/python3 and PyGObject.") from exc
    gi.require_version("Secret", "1")
    from gi.repository import GLib, Secret

    try:
        service = Secret.Service.get_sync(
            Secret.ServiceFlags.OPEN_SESSION | Secret.ServiceFlags.LOAD_COLLECTIONS, None
        )
        collections = [c for c in service.get_collections() if c.get_label() == "home_lab"]
        if len(collections) != 1:
            raise ReleaseError("Expected exactly one `home_lab` keyring in Seahorse.")
        collection = collections[0]
        if collection.get_locked():
            raise ReleaseError(f"The `home_lab` keyring is locked. {UNLOCK_HINT}")
        collection.load_items_sync(None)
        items = [
            item for item in collection.get_items()
            if item.get_label() == f"Portainer \N{EM DASH} {HOST}"
        ]
        if len(items) != 1:
            raise ReleaseError("Expected exactly one Portainer credential in `home_lab`.")
        if items[0].get_locked():
            raise ReleaseError(f"The Portainer credential is locked. {UNLOCK_HINT}")
        if items[0].load_secret_sync(None):
            secret = items[0].get_secret()
            if secret and (token := secret.get_text()):
                return token
    except GLib.Error as exc:
        raise ReleaseError(f"Could not access the WSL Secret Service. {UNLOCK_HINT}") from exc
    raise ReleaseError(f"Could not read the Portainer credential. {UNLOCK_HINT}")


class Portainer:
    def __init__(self, token: str) -> None:
        self.token = token
        endpoints = self.call("GET", "/api/endpoints")
        matches = [e for e in endpoints if e["Name"] == "local" and e["Type"] == 1]
        if len(matches) != 1 or matches[0]["Status"] != 1:
            raise ReleaseError("Expected one reachable Portainer standalone environment named local.")
        self.docker_path = f"/api/endpoints/{matches[0]['Id']}/docker"

    @contextmanager
    def request(
        self, method: str, path: str, *, body: bytes | BinaryIO | None = None,
        headers: dict[str, str] | None = None, timeout: int = 30,
        expect: tuple[int, ...] = (200,),
    ) -> Iterator[http.client.HTTPResponse]:
        # The LAN certificate has no IP SAN. Pin it before sending credentials.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(HOST, 9443, timeout=timeout, context=context)
        operation = f"{method} {path.split('?', 1)[0]}"
        try:
            conn.connect()
            if conn.sock is None or (
                hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest() != CERT_SHA256
            ):
                raise ReleaseError("Portainer TLS pin mismatch; stop and verify the certificate.")
            conn.request(method, path, body, {"X-API-Key": self.token, **(headers or {})})
            with conn.getresponse() as response:
                if response.status not in expect:
                    raise ReleaseError(f"{operation} returned HTTP {response.status}.")
                yield response
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise ReleaseError(f"{operation} failed ({type(exc).__name__}).") from exc
        finally:
            conn.close()

    def call(
        self, method: str, path: str, payload: dict[str, Any] | None = None,
        *, expect: tuple[int, ...] = (200,),
    ) -> Any:
        body = json.dumps(payload).encode() if payload is not None else None
        with self.request(
            method, path, body=body, headers={"Content-Type": "application/json"}, expect=expect,
        ) as response:
            raw = response.read()
            return json.loads(raw) if raw else None

    def docker(
        self, method: str, path: str, payload: dict[str, Any] | None = None,
        *, expect: tuple[int, ...] = (200,),
    ) -> Any:
        return self.call(method, self.docker_path + path, payload, expect=expect)


def build(api: Portainer, target: Target, revision: str) -> str:
    image = f"{REPOS[target]}:{revision}"
    params = urlencode({
        "t": image, "target": target, "rm": "true", "platform": "linux/amd64",
        "labels": json.dumps({REVISION_LABEL: revision}),
    })
    print(f"Building {image} on the Docker VM...", flush=True)
    # Spool to disk so the upload has a Content-Length without buffering in memory.
    with TemporaryFile() as archive:
        subprocess.run(["git", "archive", "--format=tar", revision], cwd=ROOT,
                       stdout=archive, check=True)
        size = archive.tell()
        archive.seek(0)
        with api.request(
            "POST", f"{api.docker_path}/build?{params}", body=archive, timeout=600,
            headers={"Content-Type": "application/x-tar", "Content-Length": str(size)},
        ) as response:
            for line in response:
                if line.strip():
                    event = json.loads(line)
                    if event.get("error") or event.get("errorDetail"):
                        raise ReleaseError("Docker reported a build error in its response stream.")
    return candidate_image(api, target, revision)


def candidate_image(api: Portainer, target: Target, revision: str) -> str:
    image = api.docker("GET", f"/images/{REPOS[target]}:{revision}/json")
    labels = image["Config"].get("Labels") or {}
    if labels.get(REVISION_LABEL) != revision:
        raise ReleaseError("The built image does not have the requested Git revision label.")
    if (image["Os"], image["Architecture"]) != ("linux", "amd64"):
        raise ReleaseError("The candidate image is not linux/amd64.")
    return image["Id"]


def wait_for_container(api: Portainer, cid: str, *, health: bool) -> None:
    end = time.monotonic() + 120
    while time.monotonic() < end:
        state = api.docker("GET", f"/containers/{cid}/json")["State"]
        status = state["Status"]
        health_status = state.get("Health", {}).get("Status")
        if health and status == "running" and health_status == "healthy":
            return
        if not health and status == "exited" and state["ExitCode"] == 0:
            return
        if status in {"exited", "dead", "restarting"} or (health and health_status == "unhealthy"):
            raise ReleaseError(
                f"Container {cid[:12]}: status={status}, health={health_status}, "
                f"exit={state['ExitCode']}."
            )
        time.sleep(2)
    raise ReleaseError(f"Timed out verifying container {cid[:12]}.")


def promote_jobs(api: Portainer, image: str) -> None:
    previous = api.docker("GET", f"/images/{SCHEDULED}/json")["Id"]
    check = api.docker(
        "POST", "/containers/create?name=stock-analysis-release-check",
        {
            "Image": image,
            "Env": ["STOCK_ANALYSIS_REQUIRED_FSTYPE=virtiofs"],
            "Cmd": ["-c", "import os, sys, polars; "
                    "sys.exit(not all(os.access(p, os.W_OK | os.X_OK) "
                    "for p in ('data', 'temp', os.environ['EDGAR_LOCAL_STORAGE_PATH'], "
                    "os.environ['HOME'], os.environ['TMPDIR'])))"],
            "HostConfig": {
                "Binds": [f"{DATA_ROOT}:/srv/stock-analysis",
                          f"{DATA_ROOT}/config:/run/stock-analysis-config:ro"],
                "ReadonlyRootfs": True, "NetworkMode": "none",
                "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
            },
        },
        expect=(201,),
    )["Id"]
    try:
        api.docker("POST", f"/containers/{check}/start", expect=(204,))
        wait_for_container(api, check, health=False)
    finally:
        api.docker("DELETE", f"/containers/{check}?force=true", expect=(204,))
    api.docker("POST", f"/images/{image}/tag?repo=stock-analysis&tag=scheduled", expect=(201,))
    if api.docker("GET", f"/images/{SCHEDULED}/json")["Id"] != image:
        raise ReleaseError(f"Could not verify {SCHEDULED}; previous image was {previous}.")
    print(f"{SCHEDULED} -> {image}; previous image: {previous}")


def promote_app(api: Portainer, image: str) -> None:
    current = api.docker("GET", f"/containers/{APP}/json")
    old = current["Id"]
    if current["Image"] == image:
        check_dashboard(api, old)
        return
    host = current["HostConfig"]
    config = current["Config"]
    if (host["NetworkMode"] not in {"default", "bridge"} or host.get("AutoRemove")
            or (config.get("Labels") or {}).get("com.docker.compose.project")):
        raise ReleaseError("Expected the existing standalone dashboard on the default bridge.")
    backup = f"{APP}-rollback-{old[:12]}"
    staged = f"{APP}-candidate-{old[:12]}"
    new = api.docker(
        "POST", f"/containers/create?name={staged}",
        {"Image": image, "HostConfig": host,
         **{key: config[key] for key in ("User", "ExposedPorts", "Env", "Labels")}},
        expect=(201,),
    )["Id"]
    try:
        api.docker("POST", f"/containers/{old}/stop?t=15", expect=(204, 304))
        api.docker("POST", f"/containers/{old}/rename?name={backup}", expect=(204,))
        api.docker("POST", f"/containers/{new}/rename?name={APP}", expect=(204,))
        api.docker("POST", f"/containers/{new}/start", expect=(204,))
        check_dashboard(api, new)
    except ReleaseError as exc:
        try:
            api.docker("DELETE", f"/containers/{new}?force=true", expect=(204, 404))
            if api.docker("GET", f"/containers/{old}/json")["Name"] != f"/{APP}":
                api.docker("POST", f"/containers/{old}/rename?name={APP}", expect=(204,))
            api.docker("POST", f"/containers/{old}/start", expect=(204, 304))
            check_dashboard(api, old)
        except ReleaseError as rollback:
            raise ReleaseError(f"{exc} Rollback failed: {rollback} Inspect {old} and {new}.") from rollback
        raise ReleaseError(f"{exc} Previous dashboard restored.") from exc
    print(f"{APP} is healthy; retained stopped rollback container {backup}.")


def check_dashboard(api: Portainer, cid: str) -> None:
    wait_for_container(api, cid, health=True)
    try:
        with urlopen(f"http://{HOST}:8501/_stcore/health", timeout=5) as response:
            if response.status == 200 and response.read(16).strip() == b"ok":
                return
    except OSError as exc:
        raise ReleaseError("Dashboard HTTP health check failed.") from exc
    raise ReleaseError("Unexpected dashboard HTTP health response.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "promote"))
    parser.add_argument("target", choices=tuple(REPOS))
    parser.add_argument("revision", help="Local Git commit or ref (use the same SHA for promotion).")
    args = parser.parse_args()
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", f"{args.revision}^{{commit}}"],
            cwd=ROOT, text=True,
        ).strip()
        api = Portainer(portainer_token())
        if args.action == "build":
            image = build(api, args.target, revision)
            print(f"Built {REPOS[args.target]}:{revision} ({image}); nothing promoted.")
        else:
            image = candidate_image(api, args.target, revision)
            if args.target == "app":
                promote_app(api, image)
            else:
                promote_jobs(api, image)
    except (ReleaseError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Release failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
