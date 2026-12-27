"""SDK worker boundary. Keep upstream logs, hidden instructions and exceptions private."""
from importlib.metadata import distributions
import os
from pathlib import Path
import socket
import sys

from .material import read, write
from ..bridges.interaction.client import InteractionClient


def main(probe, execute):
    os.umask(0o077)
    operation, directory, *args = sys.argv[1:]
    root = Path(directory)
    try:
        payload = read(root / 'input.json')
        if operation == 'probe':
            data = probe(payload)
            data['packages'] = sorted((d.metadata.get('Name', ''), d.version or '') for d in distributions())
            data['python'] = sys.version
            write(root / 'inventory.json', data)
            return
        if operation != 'trial':
            raise ValueError('unknown engine operation')
        with socket.socket(fileno=int(args[0])) as peer, peer.makefile('rwb') as stream:
            client = InteractionClient(stream)
            result = execute(payload, client, root)
            client.close()
            write(root / 'outcome.json', result)
    except Exception as exc:
        reason = type(exc).__name__
        if isinstance(exc, ModuleNotFoundError) and exc.name:
            reason += ' (' + exc.name + ')'
        write(root / 'failure.json', {'reason': reason})
        raise SystemExit(1) from None
