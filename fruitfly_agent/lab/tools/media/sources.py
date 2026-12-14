"""Open authorized sources without fetching the body for a metadata request."""
import asyncio
from contextlib import contextmanager
from io import BytesIO

from ..resources import is_resource
from ..path_utils import resolve_read_path


@contextmanager
def open_source(ctx, resources, media):
    path = ctx.args["path"]
    if is_resource(path):
        if resources is None:
            raise ValueError("resource owner is unavailable")
        reference = path.lstrip("@")
        identity = media.identify(reference) if media else None
        if identity:
            with media.streams.open(identity) as stream:
                yield stream, media.streams.size(identity), identity
        else:
            if ctx.args.get("view") == "resource":
                raise ValueError("this resource owner does not grant export")
            data = resources.read(reference)
            with BytesIO(data) as stream:
                yield stream, len(data), None
        return
    if ctx.env is None:
        raise RuntimeError("read requires an ExecutionEnv")
    resolved = resolve_read_path(ctx.env, path)
    if hasattr(ctx.env, "open_binary") and hasattr(ctx.env, "file_info"):
        info = ctx.env.file_info(resolved)
        if not info.is_ok:
            raise RuntimeError(f"Could not read file: {path}. {info.error}")
        result = ctx.env.open_binary(resolved)
        if not result.is_ok:
            raise RuntimeError(f"Could not read file: {path}. {result.error}")
        with result.unwrap() as stream:
            yield stream, info.unwrap().size, None
        return
    if ctx.args.get("view"):
        raise ValueError("streaming file access unavailable")
    data = ctx.env.read_binary_file(resolved)
    if not data.is_ok:
        raise RuntimeError(f"Could not read file: {path}. {data.error}")
    with BytesIO(data.unwrap()) as stream:
        yield stream, len(data.unwrap()), None


async def chunks(stream, signal, *, expected=None):
    size = 0
    while True:
        if signal is not None and signal.is_set():
            raise asyncio.CancelledError
        chunk = stream.read(256 * 1024)
        if not chunk:
            break
        size += len(chunk)
        yield chunk
        await asyncio.sleep(0)
    if expected is not None and size != expected:
        raise ValueError("source size changed during retention")
