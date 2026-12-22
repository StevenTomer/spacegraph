"""Directory tree model and a threaded, cross-platform scanner."""
from __future__ import annotations

import os
import posixpath
import stat
import threading
import time
from collections import deque

IS_WINDOWS = os.name == "nt"
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT


class Node:
    __slots__ = ("name", "is_dir", "parent", "children", "size", "count",
                 "error", "mount", "other", "remote")

    def __init__(self, name: str, is_dir: bool, parent: "Node | None" = None):
        self.name = name
        self.is_dir = is_dir
        self.parent = parent
        self.children: list[Node] = []
        self.size = 0      # bytes on disk, including descendants
        self.count = 0     # number of descendant entries
        self.error = False  # directory could not be read
        self.mount = False  # another filesystem, not descended into
        self.other = 0      # >0: placeholder for this many small items
        self.remote = None  # on a root: the RemoteTarget it was scanned from

    def path(self) -> str:
        parts = []
        n = self
        while n.parent is not None:
            parts.append(n.name)
            n = n.parent
        parts.append(n.name)
        if n.remote is not None:  # remote paths always use "/"
            return posixpath.join(*reversed(parts))
        return os.path.join(*reversed(parts))

    def ancestors(self):
        n = self.parent
        while n is not None:
            yield n
            n = n.parent

    def is_within(self, other: "Node") -> bool:
        n = self
        while n is not None:
            if n is other:
                return True
            n = n.parent
        return False

    def detach(self) -> None:
        """Remove this node from the tree, updating ancestor totals."""
        p = self.parent
        if p is None:
            return
        p.children.remove(self)
        for a in self.ancestors():
            a.size -= self.size
            a.count -= self.count + 1
        self.parent = None

    def replace_contents(self, new: "Node") -> None:
        """Take the scanned contents of `new` (a fresh scan of this same path)."""
        ds, dc = new.size - self.size, new.count - self.count
        self.children = new.children
        for c in self.children:
            c.parent = self
        self.size, self.count = new.size, new.count
        self.error, self.mount = new.error, False
        for a in self.ancestors():
            a.size += ds
            a.count += dc


def disk_usage(st: os.stat_result) -> int:
    blocks = getattr(st, "st_blocks", None)  # absent on Windows
    if blocks is not None:
        return blocks * 512
    return st.st_size


def _is_link(entry: os.DirEntry, st: os.stat_result) -> bool:
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)  # Python 3.12+
    if is_junction is not None and is_junction():
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def fmt_size(n: float) -> str:
    if n < 1024:
        return f"{int(n)}B"
    for unit in "KMGTPE":
        n /= 1024
        if n < 1024 or unit == "E":
            return f"{n:.0f}{unit}" if n >= 100 else f"{n:.1f}{unit}"
    return "?"


class Scanner:
    """Walks a directory tree, building Nodes as it goes.

    Totals are propagated up the tree as each entry is found, so the tree can
    be displayed while the scan is still running.
    """

    def __init__(self, path: str, one_filesystem: bool = True):
        self.root = Node(os.path.abspath(path), True)
        self.one_filesystem = one_filesystem
        self.files = 0
        self.dirs = 0
        self.errors = 0
        self.done = False
        self.started = time.monotonic()
        self.finished: float | None = None
        self._cancel = threading.Event()

    @property
    def elapsed(self) -> float:
        return (self.finished or time.monotonic()) - self.started

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            self._run()
        finally:
            self.finished = time.monotonic()
            self.done = True

    def _run(self) -> None:
        root = self.root
        try:
            st = os.stat(root.name)
        except OSError:
            root.error = True
            self.errors += 1
            return
        root.size = disk_usage(st)
        root_dev = st.st_dev
        # DirEntry.stat() leaves st_dev/st_ino at 0 on Windows, so the
        # filesystem and hard-link checks are Unix-only there.
        check_dev = self.one_filesystem and not IS_WINDOWS
        seen_inodes: set[tuple[int, int]] = set()
        queue: deque[tuple[Node, str]] = deque([(root, root.name)])

        while queue:
            if self._cancel.is_set():
                return
            parent, ppath = queue.popleft()
            try:
                it = os.scandir(ppath)
            except OSError:
                parent.error = True
                self.errors += 1
                continue
            with it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        self.errors += 1
                        continue
                    is_dir = stat.S_ISDIR(st.st_mode) and not _is_link(entry, st)
                    size = disk_usage(st)
                    if not is_dir and st.st_nlink > 1 and st.st_ino:
                        key = (st.st_dev, st.st_ino)
                        if key in seen_inodes:
                            size = 0
                        else:
                            seen_inodes.add(key)
                    node = Node(entry.name, is_dir, parent)
                    parent.children.append(node)
                    node.size = size
                    a = parent
                    while a is not None:
                        a.size += size
                        a.count += 1
                        a = a.parent
                    if is_dir:
                        self.dirs += 1
                        if check_dev and st.st_dev != root_dev:
                            node.mount = True
                        else:
                            queue.append((node, os.path.join(ppath, entry.name)))
                    else:
                        self.files += 1
