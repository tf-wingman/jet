import asyncio
import socket
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from test_connectors import FixtureTool
from test_relay import serve

from jet import relay, ssh
from jet.access import Peer, Routes
from jet.connectors import CONNECTORS
from jet.connectors.base import Disconnected
from jet.link import Link, seal
from jet.server import application
from jet.state import State


@asynccontextmanager
async def local_client(app, path):
    async def on_socket(scope, receive, send):
        await app({**scope, "server": (str(path), None)}, receive, send)

    transport = httpx.ASGITransport(app=on_socket)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://localhost/api/v1/"
    ) as client:
        yield client


async def wait_for(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.02)


def test_server_addresses_and_pairing_codes_are_validated():
    for url in (
        "http://example.org",
        "https://user@example.org",
        "https://test/?key=secret",
        "file:///home/test",
        "https://test:0",
        "https://test\\@bad",
    ):
        with pytest.raises(ValueError):
            Routes(servers=[url])
    assert Routes(servers=["https://example.org/"]).servers == ["https://example.org"]
    with pytest.raises(ValueError):
        Peer.parse("jet1.bad")


@pytest.mark.asyncio
async def test_pairing_is_single_use_revocable_and_session_scoped(tmp_path, monkeypatch):
    monkeypatch.setitem(CONNECTORS, "fixture", FixtureTool())
    host_state = State(tmp_path / "host", tmp_path / "state")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app = application(host_state, None, sock.getsockname()[1], tmp_path / "host.sock")
        async with serve(app, listener=sock), local_client(app, tmp_path / "host.sock") as host:
            session = (
                await host.post(
                    "targets", json={"transport": "local", "label": "Here", "provider": "fixture"}
                )
            ).json()
            prefix = f"targets/{session['id']}"
            invalid = await host.post("pair", json={"code": "sensitive" * 1000, "name": "Test"})
            assert invalid.status_code == 422 and "sensitive" not in invalid.text
            assert invalid.json()["message"]
            canceled = (await host.post(prefix + "/invite", json={})).json()
            assert (await host.get(prefix + "/access")).json()["pending"] == canceled["device"]
            await host.delete(prefix + "/devices/" + canceled["device"])
            assert not (await host.get(prefix + "/access")).json()["pending"]
            invitation = (await host.post(prefix + "/invite", json={})).raise_for_status().json()
            ticket = Peer.parse(invitation["code"])
            async with pair_client(tmp_path, invitation["code"]) as (client, paired, visitor):
                assert paired["session_id"] == session["session_id"]
                assert paired["active_route"] == "local"
                assert "peer" not in paired and "share" not in paired
                second = await client.post(
                    "pair", json={"code": invitation["code"], "name": "another"}
                )
                assert second.status_code == 503
                access = (await host.get(prefix + "/access")).json()
                assert access["pending"] is None
                devices = access["devices"]
                assert devices == [{"id": str(ticket.device), "name": "Laptop"}]
                assert ticket.key not in (await host.get("targets")).text
                record = next(iter(visitor.state.sharing.state.active_targets.values()))
                assert record.peer.key not in (await client.get("targets")).text
                packet = ticket.device.bytes + seal(
                    record.peer.key, {"nonce": uuid4().hex, "action": "info", "params": {}}
                )
                owner = next(iter(host_state.active_targets))
                assert await app.state.sharing.exchange(owner, packet)
                assert not await app.state.sharing.exchange(owner, packet)
                threads = await client.get(prefix + "/threads")
                assert threads.json()["items"][0]["title"] == "Example"
                response = await host.delete(prefix + "/devices/" + str(ticket.device))
                assert response.json()["revoked"]
                assert (await client.get(prefix + "/threads")).status_code == 503
                reopened = State(tmp_path / "host", tmp_path / "state")
                assert not reopened.targets[owner].share.devices


def pair_client(tmp_path, code, alias=None):
    @asynccontextmanager
    async def context():
        state = State(tmp_path / "viewer", tmp_path / "visitor")
        client_app = application(state, None, 58426, tmp_path / "user.sock")
        async with (
            client_app.router.lifespan_context(client_app),
            local_client(client_app, tmp_path / "user.sock") as client,
        ):
            result = await client.post(
                "pair", json={"code": code, "name": "Laptop", "ssh_alias": alias}
            )
            yield client, result.raise_for_status().json(), client_app

    return context()


@pytest.mark.asyncio
async def test_saved_devices_and_thread_references_survive_both_services_restarting(
    tmp_path, monkeypatch
):
    monkeypatch.setitem(CONNECTORS, "fixture", FixtureTool())
    host_socket = tmp_path / "host.sock"
    viewer_socket = tmp_path / "user.sock"
    directory = "http://localhost/native/v1/instances"

    # Reserve a port without a local listener so both connections cross the relay.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]

        @asynccontextmanager
        async def start_owner():
            state = State(tmp_path / "host", tmp_path / "state")
            app = application(state, None, port, host_socket)
            async with app.router.lifespan_context(app), local_client(app, host_socket) as host:
                yield host, app.state.sharing

        async with serve(relay.application()) as server:
            async with start_owner() as (host, sharing):
                settings = {"transport": "local", "label": "Dev", "provider": "fixture"}
                session = (await host.post("targets", json=settings)).raise_for_status().json()
                base = "targets/" + session["id"]
                invitation = await host.post(base + "/invite", json={"servers": [server]})
                code = invitation.raise_for_status().json()["code"]
                await wait_for(lambda: sharing.online)
                async with pair_client(tmp_path, code) as (client, paired, _):
                    assert paired["active_route"] == server
                    before = (await client.get(directory)).raise_for_status().json()["items"][0]

            async with start_owner() as (host, sharing):
                await wait_for(lambda: sharing.online)
                state = State(tmp_path / "viewer", tmp_path / "visitor")
                app = application(state, None, 58426, viewer_socket)
                async with (
                    app.router.lifespan_context(app),
                    local_client(app, viewer_socket) as client,
                ):
                    history = (await client.get(base + "/threads/local")).raise_for_status().json()
                    assert history["items"][0]["text"] == "localhost"
                    saved = (await client.get("targets")).json()["items"]
                    assert [t["session_id"] for t in saved] == [session["session_id"]]
                    assert saved[0]["active_route"] == server
                    assert saved[0]["direct"] is False
                    after = (await client.get(directory)).raise_for_status().json()
                    assert [i["id"] for i in after["items"]] == [before["id"]]
                    assert after["hosts"][0]["transport"] == server
                    assert after["hosts"][0]["direct"] is False
                    assert len((await host.get(base + "/access")).json()["devices"]) == 1


@pytest.mark.asyncio
async def test_disconnect_during_fork_keeps_the_original_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(Link, "routes", property(lambda link: link.peer.servers))
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    class Tool(FixtureTool):
        async def command(self, remote, thread, name, text, key):
            calls.append(name)
            started.set()
            await release.wait()
            return {"thread": await self.read(remote, "child")}

    monkeypatch.setitem(CONNECTORS, "fixture", Tool())
    state = State(tmp_path / "owner", tmp_path / "state")
    app = application(state, None, 58426, tmp_path / "host.sock")
    async with (
        app.router.lifespan_context(app),
        local_client(app, tmp_path / "host.sock") as host,
        serve(relay.application()) as first,
        serve(relay.application()) as second,
    ):
        session = (
            (
                await host.post(
                    "targets", json={"transport": "local", "provider": "fixture", "label": "Here"}
                )
            )
            .raise_for_status()
            .json()
        )
        base = "targets/" + session["id"]
        code = (await host.post(base + "/invite", json={"servers": [first, second]})).json()["code"]
        await wait_for(lambda: len(app.state.sharing.online) == 2)
        async with pair_client(tmp_path, code) as (client, paired, _):
            assert paired["active_route"] == first
            path = base + "/threads/local/commands"
            command = {"name": "fork", "key": str(uuid4())}
            pending = asyncio.create_task(client.post(path, json=command))
            await asyncio.wait_for(started.wait(), 4)
            try:
                (await host.put(base + "/routes", json={"servers": [second]})).raise_for_status()
                assert (await asyncio.wait_for(pending, 4)).status_code == 503
            finally:
                release.set()
            await wait_for(lambda: state.commands[command["key"]]["state"] == "completed")
            result = (await client.post(path, json=command)).raise_for_status().json()
            assert result["thread"]["id"] == "child"
            assert calls == ["fork"]


@pytest.mark.asyncio
async def test_failover_in_live_turn_keeps_one_owner_and_one_decision(tmp_path, monkeypatch):
    finished = asyncio.Event()
    calls = []

    class Tool(FixtureTool):
        async def run(self, remote, thread, turn, model, effort, stage, record):
            calls.append(turn["text"])
            turn["reply"] = "halfway"
            turn["decisions"]["confirm"] = {"id": "confirm", "prompt": {"title": "Continue?"}}
            record("running", turn_id="first")
            await finished.wait()
            record("completed", output_entry_id="reply")

        async def answer(self, remote, thread, turn_id, decision, choice):
            calls.append(choice)
            finished.set()
            return True

    monkeypatch.setitem(CONNECTORS, "fixture", Tool())
    state = State(tmp_path / "owner", tmp_path / "runtime")
    # Different loopback addresses stand in for two machines.
    with socket.socket() as sock:
        sock.bind(("127.0.0.2", 0))
        app = application(state, None, sock.getsockname()[1], tmp_path / "owner.sock")
        async with (
            serve(app, listener=sock) as host_address,
            local_client(app, tmp_path / "owner.sock") as host,
            serve(relay.application()) as first,
            serve(relay.application()) as second,
        ):
            session = (
                await host.post(
                    "targets", json={"transport": "local", "label": "Dev", "provider": "fixture"}
                )
            ).json()
            base = "targets/" + session["id"]
            invite = (await host.post(base + "/invite", json={"servers": [first, second]})).json()
            await wait_for(lambda: len(app.state.sharing.online) == 2)
            ssh_available = False
            original = Link._client

            async def route(self, selected):
                if selected == "ssh":
                    if not ssh_available:
                        raise ssh.SshError("Away")
                    return self._http, host_address
                return await original(self, selected)

            monkeypatch.setattr(Link, "_client", route)
            async with pair_client(tmp_path, invite["code"], "example") as (
                client,
                paired,
                visitor,
            ):
                assert paired["active_route"] == first
                link = next(iter(visitor.state.sharing.clients.values()))
                assert await link.select(force=True) == first
                # SSH went away after an earlier probe. Fail before the prompt can
                # be sent, then lose the acknowledgement from the working relay.
                link.active = "ssh"
                exchange = link._exchange
                actions = []

                async def drop_ack(route, action, params):
                    actions.append((route, action))
                    received = await exchange(route, action, params)
                    if action == "send":
                        raise Disconnected("Lost response")
                    return received

                monkeypatch.setattr(link, "_exchange", drop_ack)
                prefix = base + "/threads/local"
                key = str(uuid4())
                sent = await client.post(prefix + "/turns", json={"key": key, "text": "build"})
                assert sent.json()["state"] == "running"
                assert [route for route, action in actions if action == "send"] == ["ssh", first]
                assert (first, "receipt") in actions
                assert calls == ["build"]
                assert (await client.get(prefix + "/activity")).json()["reply"] == "halfway"
                await host.put(base + "/routes", json={"servers": [second]})
                await wait_for(lambda: len(app.state.sharing.online) == 1)
                instances = (
                    (await client.get("http://localhost/native/v1/instances"))
                    .raise_for_status()
                    .json()
                )
                assert instances["hosts"][0]["transport"] == second
                ref = instances["items"][0]["id"]
                status = (
                    await client.get(f"http://localhost/native/v1/instances/{ref}/coding")
                ).json()
                assert status["turn"]["request_id"] == key
                assert status["requests"][0]["id"] == "confirm"
                ssh_available = True
                assert await link.select(force=True) == "ssh"
                await client.post(prefix + "/turns", json={"key": key, "text": "build"})
                assert calls == ["build"]
                answer = await client.post(
                    f"http://localhost/native/v1/instances/{ref}/turns/{key}/requests/confirm/answer",
                    headers={"Idempotency-Key": str(uuid4())},
                    json={"choice": "yes"},
                )
                assert answer.raise_for_status().json()["closed"]
                assert (await client.get("operations/" + key)).json()["state"] == "completed"
                assert calls == ["build", "yes"]
