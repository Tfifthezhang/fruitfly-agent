"""Exercise the existing three-tool path without a live service or model."""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

import httpx

from fruitfly_agent.core.session import Session
from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.interactive import AgentApplication
from fruitfly_agent.lab.environment import LocalEnv
from fruitfly_agent.lab.environment.methods.remote import SshConfig, SshEnv
from fruitfly_agent.lab.tools import create_read_tool, create_write_tool
from fruitfly_agent.lab.tools.media_resources import MediaResourceView
from fruitfly_agent.lab.tools.resources import ResourceRegistry
from fruitfly_agent.lab.tools.web.client import WebClient, WebConfig, WebError
from fruitfly_agent.lab.tools.web.services.direct_media import DirectMediaFetch
from fruitfly_agent.run import RunApplicationFactory
from fruitfly_agent.run.storage.artifacts import DataArtifactStore
from fruitfly_agent.run.storage.media import SessionMedia
from tests.support.faux_provider import FauxProvider
from tests.support.media import write_models
from tests.support.ssh import SftpFixture


class Body(httpx.AsyncByteStream):
    def __init__(self, count):
        self.count = count

    async def __aiter__(self):
        for _ in range(self.count):
            yield bytes(65536)


async def public(url):
    pass


class ResourceStreamsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.env = LocalEnv(str(self.root))
        self.store = DataArtifactStore(self.root / "artifacts")
        self.session = self.enterContext(Session(self.root / "session.jsonl"))
        self.media = SessionMedia(self.store, self.session)
        self.registry = ResourceRegistry()
        self.view = MediaResourceView(self.registry, self.media.read, self.media.put, self.media)
        self.read = create_read_tool(resources=self.registry, media=self.view)
        self.write = create_write_tool(streams=self.media)

    async def call(self, tool, *, signal=None, **args):
        return await tool.execute(ToolCallContext("call", tool.name, args, self.env, signal=signal))

    async def test_original_round_trip_and_recovery_without_body_materialization(self):
        write_models(self.root, vision=False)
        provider = FauxProvider()
        factory = RunApplicationFactory(cwd=self.root, user_root=self.root / "host", environment={},
                                        provider_registry=Mock(create=Mock(return_value=provider)))
        factory.configuration.set_mechanism("web-fetch-tool", enabled=True)
        factory.configuration.save()
        factory.reload_configuration()
        app = AgentApplication(factory)
        self.addAsyncCleanup(app.close)
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, stream=Body(512))

        def client(config, *, network_options):
            return WebClient(config, transport=httpx.MockTransport(respond), check_url=public)

        with patch("fruitfly_agent.lab.tools.web.registration.WebClient", side_effect=client):
            await app.start()
            session = Path(app.status.session_path)
            provider.respond_tool_call("web_fetch", {"url": "https://example.com/data", "action": "resource"})
            provider.respond_text("retained")
            result = await app.submit("Acquire original")
            item = next(json.loads(m.text) for m in result.messages if m.role == "toolResult")
            self.assertEqual(item["size_bytes"], 32 * 1024**2)
            self.assertEqual(item["mime"], "application/octet-stream")
            await app.close()
            with patch.object(SessionMedia, "read", side_effect=AssertionError("whole-body read")):
                await app.start(resume=True, session_path=session)
                provider.respond_tool_call("read", {"path": item["read_path"], "view": "metadata"})
                provider.respond_tool_call("write", {"path": "saved.bin", "resource_id": item["resource_id"]})
                provider.respond_text("saved")
                result = await app.submit("Inspect and export")
                self.assertFalse(any(m.is_error for m in result.messages if m.role == "toolResult"))
                with (self.root / "saved.bin").open("rb") as stream:
                    self.assertEqual(item["resource_id"], "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest())
        self.assertEqual(len(requests), 1)

    async def test_limits_partial_transfer_and_redirect_never_publish(self):
        for status, headers, limit in [(200, {}, 4096), (200, {"content-length": "7"}, 100000),
                                       (206, {}, 100000), (302, {"location": "http://example.com"}, 100000)]:
            client = WebClient(WebConfig(max_retries=0), check_url=public,
                transport=httpx.MockTransport(lambda req: httpx.Response(status, headers=headers, stream=Body(1))))
            self.addAsyncCleanup(client.close)
            with self.assertRaises(WebError):
                await DirectMediaFetch(client).resource("https://example.com/", self.media, limit=limit)
            self.assertFalse(self.media.grants)
            self.assertEqual([], list(self.store.root.glob("*")))

    async def test_corruption_and_cancellation_preserve_existing_destination(self):
        src, dst = self.root / "source", self.root / "dest"
        src.write_bytes(bytes(1024**2))
        dst.write_bytes(b"old")
        saved = await self.call(self.read, path="source", view="resource")
        identity = saved.details["resource_id"]
        signal = asyncio.Event()
        asyncio.get_running_loop().call_soon(signal.set)
        with self.assertRaises(asyncio.CancelledError):
            await self.call(self.write, signal=signal, path="dest", resource_id=identity)
        self.assertEqual(dst.read_bytes(), b"old")
        (self.store.root / identity[7:]).write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError, "hash check"):
            await self.call(self.write, path="dest", resource_id=identity)
        self.assertEqual(dst.read_bytes(), b"old")
        self.assertEqual([], list(self.root.glob(".fruitfly-*")))
        with self.assertRaisesRegex(ValueError, "hash check"):
            SessionMedia(self.store, self.session)

    async def test_remote_import_export_and_session_isolation(self):
        remote = self.root / "server"
        self.env = SshEnv(SshConfig(host="server.example", cwd="/srv/project"),
                          username="test", password="fixture")
        self.env._sftp = SftpFixture(remote)
        self.addAsyncCleanup(self.env.close)
        folder = remote / "srv/project"
        folder.mkdir(parents=True)
        (folder / "src").write_bytes(b"remote\x00binary")
        from fruitfly_agent.core.tool_runtime.authorization import AuthorizationRequest
        from fruitfly_agent.lab.catalog import PermissionPolicy
        policy = PermissionPolicy(self.root)
        backend = self.env
        _, denied = backend.with_permissions(policy, confirm=None)
        request = AuthorizationRequest("id", "read", {"path": "src", "view": "resource"}, self.read.permission)
        async with denied.authorize(request) as decision:
            self.assertFalse(decision.allowed)

        from fruitfly_agent.core.data_model import MediaCapabilities
        native = create_read_tool(self.media.put, media=self.view,
            media_capabilities=MediaCapabilities(["text", "audio"], audio_types=["audio/wav"]))
        with wave.open(str(folder / "audio.wav"), "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", ""))
            wav.writeframes(b"AB"*100)
        self.env, _ = backend.with_permissions(policy, confirm=None)
        with self.assertRaises(PermissionError):
            await self.call(native, path="audio.wav")
        self.assertFalse(self.media.grants)

        async def approve(prompt, signal):
            self.assertIn("remote original", prompt.summary)
            return "once"

        self.env, allowed = backend.with_permissions(policy, confirm=approve)
        observed = await self.call(native, path="audio.wav")
        self.assertEqual(observed.content[-1].type, "audio")
        async with allowed.authorize(request) as decision:
            self.assertTrue(decision.allowed)
            result = await self.call(self.read, path="src", view="resource")
        identity = result.details["resource_id"]
        await self.call(self.write, path="saved", resource_id=identity)
        self.assertEqual((folder / "saved").read_bytes(), b"remote\x00binary")
        self.assertFalse((self.root / "saved").exists())
        with Session(self.root / "other.jsonl") as other:
            with self.assertRaisesRegex(ValueError, "not granted"):
                SessionMedia(self.store, other).open(identity)

    async def test_read_only_mount_cannot_be_exported(self):
        path = self.registry.mount("private", lambda key: b"private") + "text"
        with self.assertRaisesRegex(ValueError, "does not grant"):
            await self.call(self.read, path=path, view="resource")

    async def test_audio_and_selector_validation(self):
        with wave.open(str(self.root / "audio.wav"), "wb") as file:
            file.setparams((1, 2, 8000, 0, "NONE", ""))
            file.writeframes(bytes(16000))
        result = await self.call(self.read, path="audio.wav", start=0.25, end=0.5)
        self.assertIn("[2000, 4000)", result.content[-1].text)
        for args in (dict(start=1), dict(start=1, end=1), dict(start=0, end=3, fps=5),
                     dict(view="metadata", pages=[1]), dict(region=[0, 0, -1, 2]),
                     dict(pages=[1, 1]), dict(start=0, end=float("nan")), dict(view=None)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                await self.call(self.read, path="missing", **args)

    async def test_failed_or_cancelled_download_never_grants_partial_artifact(self):
        signal = asyncio.Event()

        class Interrupted(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield bytes(65536)
                signal.set()
                yield bytes(65536)

        client = WebClient(check_url=public, transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=Interrupted())))
        self.addAsyncCleanup(client.close)
        with self.assertRaises(asyncio.CancelledError):
            await DirectMediaFetch(client).resource("https://example.com/a", self.media,
                                                    limit=200000, signal=signal)
        self.assertFalse(self.media.grants)
        self.assertEqual([], list(self.store.root.iterdir()))

    async def test_two_routes_one_payload_and_two_redacted_origins(self):
        client = WebClient(check_url=public, transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"body")))
        self.addAsyncCleanup(client.close)
        for name in ("a", "b"):
            item = await DirectMediaFetch(client).resource(
                f"https://example.com/{name}?opaque=discard", self.media, limit=10)
            self.assertNotIn("discard", str(item))
        origins = [e.payload["origin"] for e in self.session.read_all()
                   if e.type == "meta" and e.payload.get("kind") == "resourceSource"]
        self.assertEqual(len(set(origins)), 2)
        self.assertNotIn("discard", str(origins))
        self.assertEqual(len(self.media.grants), 1)
        self.assertEqual(len(list(self.store.root.iterdir())), 1)

    async def test_multibyte_text_spanning_chunks_and_metadata_without_retention(self):
        path = self.root / "large.txt"
        path.write_text("a" * 262143 + "€sample\nlast", encoding="utf-8")
        result = await self.call(self.read, path=path.name, view="metadata")
        self.assertEqual(result.details["size_bytes"], path.stat().st_size)
        self.assertFalse(self.media.grants)
        page = await self.call(self.read, path=path.name, character_offset=262143, character_limit=7)
        self.assertTrue(page.content[0].text.startswith("€sample"))
        self.assertEqual("last", (await self.call(self.read, path=path.name, offset=2)).content[0].text)
