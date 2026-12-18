"""Small original image containers and model declarations for offline tests."""
import base64
import struct
import zlib

from fruitfly_agent.core.data_model import ImageBlock


def png_bytes():
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00')) + chunk(b'IEND', b''))


def image():
    return ImageBlock(base64.b64encode(png_bytes()).decode('ascii'), 'image/png')


def write_models(root, *, vision=True):
    path = root / '.fruitfly/models.yaml'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('models:\n  offline:\n    sdk: openai\n    protocol: chat-completions\n'
                    '    model: offline-model\n    api_key_env: TEST_KEY\n    context_window: 16000\n'
                    '    max_output_tokens: 1024\n    capabilities:\n      input_modalities: ' + ('[text, image]' if vision else '[text]') + '\n')


class MediaHostFixture:
    """Explicit isolated host storage for complete web-tool unit tests."""
    def __init__(self):
        from fruitfly_agent.lab.tools.resources import ResourceRegistry
        from fruitfly_agent.lab.tools.media_resources import MediaResourceView
        self.data = {}
        self.registry = ResourceRegistry()
        self.view = MediaResourceView(self.registry, self.data.__getitem__, self.put)

    def put(self, data, mime, origin):
        import hashlib
        identity = 'sha256:' + hashlib.sha256(data).hexdigest()
        self.data[identity] = data
        return identity


def complete_web_fetch_tool(client=None, **kwargs):
    from fruitfly_agent.lab.tools.methods.web_fetch.algorithm import create_web_fetch_tool
    from fruitfly_agent.lab.tools.web.services.direct_media import DirectMediaFetch
    host = MediaHostFixture()
    if client is None:
        # Text injection tests never execute this media service.
        class UnusedMedia:
            name = 'fixture'
            async def extract(self, *args, **kwargs):
                raise AssertionError('unexpected media extraction')
            async def download(self, *args, **kwargs):
                raise AssertionError('unexpected media download')
        media = UnusedMedia()
    else:
        media = DirectMediaFetch(client)
    return create_web_fetch_tool(client, media_service=media, media_resources=host.view, **kwargs)


def media_assembly_context(*args, **kwargs):
    from fruitfly_agent.lab.catalog import AssemblyContext
    host = MediaHostFixture()
    kwargs.setdefault('media_reader', host.data.__getitem__)
    kwargs.setdefault('media_writer', host.put)
    return AssemblyContext(*args, **kwargs)
