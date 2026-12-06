"""Bounded image canvas metadata; this does not decode compressed pixels."""
import struct

from fruitfly_agent.core.data_model.media import validate_image
from .client import WebError


def image_metadata(data):
    try:
        mime = validate_image(data)
        if mime == 'image/png':
            width, height = struct.unpack('>II', data[16:24])
        elif mime == 'image/gif':
            width, height = struct.unpack('<HH', data[6:10])
        elif mime == 'image/jpeg':
            position = 2
            while position < len(data):
                if data[position] != 255:
                    raise ValueError('invalid JPEG marker')
                while position < len(data) and data[position] == 255:
                    position += 1
                marker = data[position]
                position += 1
                if marker in {0xD8, 0x01, *range(0xD0, 0xD8)}:
                    continue
                if marker in {0xDA, 0xD9}:
                    raise ValueError('JPEG dimensions are missing')
                size = struct.unpack('>H', data[position:position + 2])[0]
                if size < 2 or position + size > len(data):
                    raise ValueError('invalid JPEG segment')
                if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                    if size < 8:
                        raise ValueError('invalid JPEG frame')
                    height, width = struct.unpack('>HH', data[position + 3:position + 7])
                    break
                position += size
            else:
                raise ValueError('JPEG frame is missing')
        else:
            kind = data[12:16]
            size = struct.unpack('<I', data[16:20])[0]
            if 20 + size > len(data):
                raise ValueError('truncated WebP chunk')
            if kind == b'VP8X' and size >= 10:
                width = 1 + int.from_bytes(data[24:27], 'little')
                height = 1 + int.from_bytes(data[27:30], 'little')
            elif kind == b'VP8L' and size >= 5 and data[20] == 0x2F:
                bits = int.from_bytes(data[21:25], 'little')
                width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif kind == b'VP8 ' and size >= 10 and data[23:26] == b'\x9d\x01\x2a':
                width, height = (value & 0x3FFF for value in struct.unpack('<HH', data[26:30]))
            else:
                raise ValueError('unsupported WebP dimensions')
        if width <= 0 or height <= 0 or max(width, height) > 32768 or width * height > 40_000_000:
            raise WebError('image_dimensions_exceeded', 'Image dimensions exceed the supported bounds.')
        return mime, width, height
    except WebError:
        raise
    except (ValueError, IndexError, struct.error):
        raise WebError('invalid_image', 'The image container or dimensions are invalid.') from None
