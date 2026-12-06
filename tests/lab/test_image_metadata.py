"""Bounded metadata rejects unsupported and malformed containers."""
import unittest
from fruitfly_agent.lab.tools.web.image_metadata import image_metadata
from fruitfly_agent.lab.tools.web.client import WebError
from tests.support.media import png_bytes


class ImageMetadataTests(unittest.TestCase):
    def test_png_dimensions(self):
        self.assertEqual(('image/png', 1, 1), image_metadata(png_bytes()))

    def test_truncated_and_forged_containers(self):
        for body in (png_bytes()[:-1], b'\xff\xd8\xfffake\xff\xda\xff\xd9', b'GIF89a', b'RIFF0000WEBP', b'<html>'):
            with self.subTest(body=body), self.assertRaises(WebError):
                image_metadata(body)

    def test_gif_jpeg_and_webp_canvas_headers(self):
        import base64
        import struct
        gif = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
        # These JPEG/WebP fixtures exercise container metadata only, not pixel decoding.
        jpeg = b'\xff\xd8\xff\xc0\x00\x0b\x08\x00\x03\x00\x05\x01\x01\x11\x00\xff\xda\xff\xd9'
        body = b'VP8X' + struct.pack('<I', 10) + b'\0' * 4 + (4).to_bytes(3, 'little') + (2).to_bytes(3, 'little')
        webp = b'RIFF' + struct.pack('<I', len(body) + 4) + b'WEBP' + body
        for data, expected in ((gif, ('image/gif', 1, 1)), (jpeg, ('image/jpeg', 5, 3)), (webp, ('image/webp', 5, 3))):
            with self.subTest(mime=expected[0]):
                self.assertEqual(expected, image_metadata(data))

    def test_excessive_gif_dimensions_are_rejected(self):
        import struct
        data = b'GIF89a' + struct.pack('<HH', 65535, 65535) + b'\0\0\0;'
        with self.assertRaises(WebError) as failure:
            image_metadata(data)
        self.assertEqual('image_dimensions_exceeded', failure.exception.code)
