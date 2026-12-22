"""Refuses to run if uploads could land on a real disk.

Python's multipart parser keeps an upload over 1 MiB in a temporary file. In the container the
temp folder is a tmpfs (RAM). This check makes that a startup condition instead of a hope.
"""

from __future__ import annotations

import os
from typing import Optional

RAM_FILESYSTEMS = ("tmpfs", "ramfs")


def mount_type(path: str, mounts_text: str, resolve=os.path.realpath) -> Optional[str]:
    """File system type of the mount that holds `path` (longest matching mount point)."""
    path = resolve(path)
    best, kind = "", None
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        point = parts[1].replace("\\040", " ")
        inside = path == point or path.startswith(point.rstrip("/") + "/")
        if inside and len(point) >= len(best):
            best, kind = point, parts[2]
    return kind


def assert_ram_only(path: str, mounts_file: str = "/proc/mounts", resolve=os.path.realpath) -> None:
    try:
        with open(mounts_file, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        raise RuntimeError(f"cannot check that {path} is RAM-backed (no {mounts_file}): run the service in its container") from None
    kind = mount_type(path, text, resolve)
    if kind not in RAM_FILESYSTEMS:
        raise RuntimeError(f"the temp folder {path} is on '{kind}', not a RAM file system: uploads could reach the disk")
