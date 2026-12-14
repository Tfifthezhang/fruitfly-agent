"""Offline media acquisition contracts and original-byte handoff."""
import hashlib
import tempfile
import unittest
from pathlib import Path

import httpx

from fruitfly_agent.core.tool_runtime import ToolCallContext
from fruitfly_agent.lab.tools.web.client import WebClient, WebConfig, WebError
from fruitfly_agent.lab.tools.web.services.direct import DirectFetch
from fruitfly_agent.lab.tools.web.services.direct_media import DirectMediaFetch
from fruitfly_agent.lab.tools.methods.web_fetch.algorithm import create_web_fetch_tool
from fruitfly_agent.lab.tools.media_resources import MediaResourceView
from fruitfly_agent.lab.tools.resources import ResourceRegistry
from fruitfly_agent.lab.tools.methods.read.algorithm import create_read_tool
from fruitfly_agent.lab.tools.methods.write.algorithm import create_write_tool
from fruitfly_agent.lab.environment import LocalEnv
from tests.support.media import png_bytes


def context(call_id, name, arguments, env=None):
    return ToolCallContext(call_id, name, arguments, env)


async def public(url):
    pass


class WebMediaTests(unittest.IsolatedAsyncioTestCase):
    def make_tool(self, respond, maximum=25):
        client = WebClient(WebConfig(max_retries=0), transport=httpx.MockTransport(respond), check_url=public)
        self.addAsyncCleanup(client.close)
        registry = ResourceRegistry()
        self.addCleanup(registry.close)
        data = {}
        def put(body, mime, origin):
            identity = 'sha256:' + hashlib.sha256(body).hexdigest()
            data[identity] = body
            return identity
        view = MediaResourceView(registry, data.__getitem__, put)
        tool = create_web_fetch_tool(service=DirectFetch(client), media_service=DirectMediaFetch(client),
                                     media_resources=view, max_media_items=maximum)
        return tool, client, registry, data

    async def test_extract_download_view_and_save_original_bytes(self):
        requests = []
        image = png_bytes()
        def respond(request):
            requests.append(request)
            if request.url.path == '/page':
                return httpx.Response(200, headers={'Content-Type': 'text/html'}, text=
                    '<title>Product</title><h1>Robot</h1><img src="/robot.png" alt="Product photo">'
                    '<a href="/report.pdf?download=1">Report</a>')
            return httpx.Response(200, content=image, headers={'Content-Type': 'application/octet-stream'})
        tool, _, registry, data = self.make_tool(respond)
        listed = await tool.execute(context('a', 'web_fetch', {'action': 'extract_media', 'url': 'https://example.com/page'}))
        self.assertEqual('https://example.com/robot.png', listed.details['images'][0]['url'])
        self.assertEqual('pdf', listed.details['assets'][0]['kind'])
        result = await tool.execute(context('b', 'web_fetch', {'action': 'download_image',
            'url': listed.details['images'][0]['url'], 'source_page_url': 'https://example.com/page?secret=ignored'}))
        self.assertEqual('https://example.com/', requests[-1].headers['referer'])
        self.assertNotIn('authorization', requests[-1].headers)
        self.assertEqual((1, 1), (result.details['width'], result.details['height']))
        self.assertFalse(result.details['source_page_verified'])
        viewed = await create_read_tool(resources=registry).execute(context('c', 'read', {'path': result.details['read_path']}))
        self.assertTrue(any(block.type == 'image' for block in viewed.content))
        with tempfile.TemporaryDirectory() as directory:
            await create_write_tool(data.__getitem__).execute(context('d', 'write',
                {'path': 'image.png', 'resource_id': result.details['resource_id']}, LocalEnv(directory)))
            self.assertEqual(image, (Path(directory) / 'image.png').read_bytes())

    async def test_wrong_action_arguments_fail_without_http(self):
        tool, _, _, _ = self.make_tool(lambda _: self.fail('invalid arguments reached HTTP'), maximum=2)
        for arguments in ({'action': None}, {'action': 'download_image', 'offset': 1},
                          {'action': 'extract_media', 'max_items': 3}, {'action': 'download_image', 'min_long_edge': True},
                          {'action': 'text', 'save_path': 'x'}):
            with self.subTest(arguments=arguments), self.assertRaises(WebError):
                await tool.execute(context('bad', 'web_fetch', {'url': 'https://example.com', **arguments}))

    async def test_html_disguised_as_image_is_evicted_and_never_registered(self):
        requests = []
        def respond(request):
            requests.append(request)
            return httpx.Response(200, text='<html>login</html>')
        tool, _, _, data = self.make_tool(respond)
        for _ in range(2):
            with self.assertRaises(WebError) as failure:
                await tool.execute(context('bad', 'web_fetch', {'action': 'download_image', 'url': 'https://example.com/fake.jpg'}))
            self.assertEqual('not_image', failure.exception.code)
        self.assertEqual(2, len(requests))
        self.assertEqual({}, data)

    async def test_small_image_has_no_grant(self):
        tool, _, _, data = self.make_tool(lambda _: httpx.Response(200, content=png_bytes()))
        with self.assertRaises(WebError) as failure:
            await tool.execute(context('small', 'web_fetch', {'action': 'download_image', 'url': 'https://example.com/i', 'min_long_edge': 900}))
        self.assertEqual('image_too_small', failure.exception.code)
        self.assertFalse(data)

    def test_complete_tool_requires_all_host_dependencies(self):
        from fruitfly_agent.lab.tools.methods.web_fetch.algorithm import create_web_fetch_tool
        with self.assertRaisesRegex(ValueError, 'requires text/media services'):
            create_web_fetch_tool(service=object())

    def test_removed_capability_field_is_rejected(self):
        from fruitfly_agent.lab.catalog import builtin_catalog, MechanismSelection
        for value in (True, False):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'media_enabled'):
                builtin_catalog().resolve((MechanismSelection('web-fetch-tool', parameters={'media_enabled': value}),))

    async def test_complete_schema_is_independent_of_text_service(self):
        tool, _, _, _ = self.make_tool(lambda _: self.fail('construction sent HTTP'))
        self.assertEqual(['text', 'extract_media', 'download_image'], tool.parameters['properties']['action']['enum'])
        self.assertEqual('network_read', tool.permission.operation)
        self.assertNotIn('When enabled', tool.description)

    async def test_cursor_reaches_later_assets_and_is_bound_to_page(self):
        tool, _, _, _ = self.make_tool(lambda _: httpx.Response(200, headers={"Content-Type": "text/html"},
            text='<img src="/small.png"><a href="/demo.mp4">Original</a>'), maximum=1)
        args = {"url": "https://example.com/post", "action": "extract_media"}
        first = await tool.execute(context("one", "web_fetch", args))
        second = await tool.execute(context("two", "web_fetch", dict(args, cursor=first.details["next_cursor"])))
        self.assertTrue(first.details["truncated"])
        self.assertEqual("https://example.com/demo.mp4", second.details["assets"][0]["url"])
        self.assertIsNone(second.details["next_cursor"])
        with self.assertRaisesRegex(WebError, "stale_cursor"):
            await tool.execute(context("other", "web_fetch",
                dict(args, url="https://example.com/other", cursor=first.details["next_cursor"])))
