"""Launch one native Session on an inherited private descriptor."""
import asyncio
import os
from pathlib import Path
import socket
import sys
from .session import serve


def main():
    descriptor, bundle = sys.argv[1:]
    os.umask(0o077)
    with socket.socket(fileno=int(descriptor)) as channel, channel.makefile('rwb') as stream:
        try:
            asyncio.run(serve(stream, Path(bundle), Path.cwd()))
        except BaseException as exc:
            from fruitfly_agent.runtime_spec.interaction import send
            try:
                send(stream, 'error', 'host', reason=type(exc).__name__)
            except OSError:
                pass
            raise SystemExit(1) from None


if __name__ == '__main__':
    main()
