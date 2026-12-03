"""Bounded read-only project capture over filesystem operations."""
from pathlib import PurePosixPath
import posixpath
import stat


def capture_project_files(sftp, directory, roots):
    """Capture explicit roots; interpretation belongs to the requesting owner."""
    result = {}
    visited = 0
    total = 0
    def walk(relative, depth):
        nonlocal visited, total
        if depth > 32:
            raise ValueError('project source depth limit exceeded')
        visited += 1
        if visited > 4096:
            raise ValueError('project source entry limit exceeded')
        path = posixpath.join(directory, relative)
        try:
            info = sftp.lstat(path)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode):
            return
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(sftp.listdir_attr(path), key=lambda entry: entry.filename):
                if child.filename.startswith('.') or child.filename in {'node_modules', '__pycache__'}:
                    continue
                walk(posixpath.join(relative, child.filename), depth + 1)
        elif stat.S_ISREG(info.st_mode):
            if info.st_size > 10 * 1024 * 1024:
                raise ValueError('project source file exceeds its byte limit')
            with sftp.open(path, 'rb') as stream:
                data = stream.read(10 * 1024 * 1024 + 1)
            total += len(data)
            if len(data) > 10 * 1024 * 1024 or total > 100 * 1024 * 1024:
                raise ValueError('project source capture exceeds its byte limit')
            result[relative] = data
    for root in dict.fromkeys(roots):
        relative = PurePosixPath(root)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('project source must be relative to its workspace')
        escaped = False
        prefix = directory
        for part in relative.parts:
            prefix = posixpath.join(prefix, part)
            try:
                if stat.S_ISLNK(sftp.lstat(prefix).st_mode):
                    escaped = True
                    break
            except FileNotFoundError:
                escaped = True
                break
        if escaped:
            continue
        # Check exact spelling at the selected root even on case-insensitive servers.
        parent, name = posixpath.split(str(relative))
        try:
            names = {entry.filename for entry in sftp.listdir_attr(posixpath.join(directory, parent))}
        except FileNotFoundError:
            continue
        if name in names:
            walk(str(relative), 0)
    return result
