from __future__ import annotations

import sys
from contextlib import contextmanager
from types import ModuleType
from unittest.mock import Mock, call

import pytest

from scripts import release_homelab as release


def test_locked_keyring_stops_before_reading_credentials(monkeypatch) -> None:
    collection = Mock()
    collection.get_label.return_value = "home_lab"
    collection.get_locked.return_value = True
    gi = ModuleType("gi")
    gi.require_version = Mock()
    repository = ModuleType("gi.repository")
    repository.GLib = Mock(Error=OSError)
    repository.Secret = Mock()
    repository.Secret.ServiceFlags.OPEN_SESSION = 1
    repository.Secret.ServiceFlags.LOAD_COLLECTIONS = 2
    repository.Secret.Service.get_sync.return_value.get_collections.return_value = [collection]
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)

    with pytest.raises(release.ReleaseError, match="seahorse.*WSL"):
        release.portainer_token()
    collection.load_items_sync.assert_not_called()


def test_build_rejects_engine_error_in_successful_http_stream(monkeypatch) -> None:
    monkeypatch.setattr(release.subprocess, "run", Mock())

    @contextmanager
    def response(*args, **kwargs):
        yield iter([b'{"stream":"Step 1"}\n', b'{"errorDetail":{"message":"build failed"}}\n'])

    api = Mock(docker_path="/api/endpoints/3/docker", request=response)
    with pytest.raises(release.ReleaseError, match="Docker reported a build error"):
        release.build(api, "app", "a" * 40)
    api.docker.assert_not_called()


def test_failed_job_smoke_check_cleans_up_without_moving_tag() -> None:
    api = Mock()
    api.docker.side_effect = [
        {"Id": "previous"},
        {"Id": "smoke"},
        None,
        {"State": {"Status": "exited", "ExitCode": 71}},
        None,
    ]
    with pytest.raises(release.ReleaseError, match="exit=71"):
        release.promote_jobs(api, "sha256:new")
    assert api.docker.call_args_list[-1] == call(
        "DELETE", "/containers/smoke?force=true", expect=(204,)
    )
    assert not any("/tag?" in request.args[1] for request in api.docker.call_args_list)


def test_unhealthy_dashboard_restores_previous_container(monkeypatch) -> None:
    api = Mock()
    api.docker.side_effect = [
        {
            "Id": "old",
            "Image": "sha256:old",
            "Config": {"User": "10001", "ExposedPorts": {}, "Env": [], "Labels": {}},
            "HostConfig": {"NetworkMode": "default", "ReadonlyRootfs": True},
        },
        {"Id": "new"},
        None, None, None, None,
        None,
        {"Name": "/stock-analysis-app-rollback-old"},
        None, None,
    ]
    health = Mock(side_effect=[release.ReleaseError("health check failed"), None])
    monkeypatch.setattr(release, "check_dashboard", health)
    with pytest.raises(release.ReleaseError, match="Previous dashboard restored"):
        release.promote_app(api, "sha256:new")
    assert api.docker.call_args_list[-4:] == [
        call("DELETE", "/containers/new?force=true", expect=(204, 404)),
        call("GET", "/containers/old/json"),
        call("POST", "/containers/old/rename?name=stock-analysis-app", expect=(204,)),
        call("POST", "/containers/old/start", expect=(204, 304)),
    ]
    assert health.call_args_list == [call(api, "new"), call(api, "old")]
