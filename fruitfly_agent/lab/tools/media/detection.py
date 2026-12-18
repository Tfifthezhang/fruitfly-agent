"""Prefix hints only. A decoder must validate a format before interpreting it."""
import codecs
from fruitfly_agent.core.data_model.media import image_type


def detect(prefix: bytes) -> str:
    data = prefix[:4096]
    image = image_type(data)
    if image:
        return image
    if data.startswith(b'%PDF-'):
        return 'application/octet-stream'
    if data.startswith(b'RIFF') and data[8:12] == b'WAVE':
        return 'audio/wav'
    if data[4:8] == b'ftyp':
        return 'audio/mp4' if data[8:11] == b'M4A' else 'video/mp4'
    if data.startswith(b'\x1aE\xdf\xa3'):
        return 'video/x-matroska'
    if data.startswith(b'fLaC'):
        return 'audio/flac'
    if data.startswith(b'OggS'):
        return 'application/ogg'
    if data.startswith(b'ID3') or (data[:1] == b'\xff' and len(data) >= 2 and data[1] & 0xe0 == 0xe0):
        return 'audio/mpeg'
    if data and b'\x00' not in data:
        try:
            text = codecs.getincrementaldecoder('utf-8')().decode(data)
            if text.lstrip().lower().startswith(('<!doctype html', '<html')):
                return 'text/html'
            return 'text/plain'
        except UnicodeDecodeError:
            pass
    return 'application/octet-stream'
