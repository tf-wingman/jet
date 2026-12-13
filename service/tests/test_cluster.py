from uuid import uuid4

import httpx
import pytest

from air_command.cluster import Cluster, Clusters, ClusterSettings
from air_command.state import Conflict, Target


def test_cluster_urls_limit_cleartext_to_local_development():
    assert ClusterSettings(label="Local", hangar="http://127.0.0.1:57410/api/v1")
    for endpoint in ("http://remote/api/v1", "https://user@remote/api/v1", "https://remote/?x=y"):
        with pytest.raises(ValueError):
            ClusterSettings(label="Invalid", hangar=endpoint)


@pytest.mark.asyncio
async def test_managed_refs_and_unavailable_owner_are_scoped(tmp_path, monkeypatch):
    cluster = Cluster(
        label="local",
        hangar="http://127.0.0.1:57410/api/v1",
        id=uuid4(),
        identity="deployment",
        services={"hangar": "deployment"},
    )
    path = tmp_path / "configuration"
    data = tmp_path / "state"
    integration = Clusters(path, data)
    integration.records[cluster.id] = cluster
    integration.bindings[str(cluster.id)] = {"codex:managed": "instance-id"}
    integration.members[str(cluster.id)] = [{"host": "shared", "user": "dev"}]

    async def unavailable(_):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(integration, "refresh", unavailable)
    shared = Target(
        id=uuid4(),
        account="dev",
        hostname="shared",
        version="1",
        label="S",
        alias="shared",
        provider="codex",
    )
    independent = shared.model_copy(update={"hostname": "other", "alias": "other"})
    with pytest.raises(Conflict, match="managed thread"):
        await integration.require_independent(shared, "managed")
    with pytest.raises(Conflict, match="ownership"):
        await integration.require_independent(shared, "unknown")
    await integration.require_independent(independent, "managed")
    integration.bindings[str(cluster.id)]["codex:managed"] = {
        "instance-id": {"host": "shared", "user": "dev"}
    }
    other_account = shared.model_copy(update={"account": "other-dev"})
    assert integration.owned(shared, "managed")
    assert not integration.owned(other_account, "managed")
    assert not integration.owned(independent, "managed")
    await integration.require_independent(independent, "unknown")
