"""Scanning a folder on another machine over ssh.

The system's ssh client is used, so ~/.ssh/config, keys, agents and jump
hosts all work. A small Python program is sent to the remote python3 on
stdin; it walks the tree and streams compact records back:

    H <size> <total> <used> <free> <root>
                         header: the resolved root, its own size, and its disk's
                         total, used and free bytes (all 0 if unknown)
    <pid> d <id> <size> <name>   folder, scanned (ids number folders; root is 0)
    <pid> D <id> <size> <name>   folder on another filesystem, not scanned
    <pid> f <size> <name>        anything else
    E <id>               folder could not be read
    Z                    the scan finished

Records end with a NUL byte. Names are raw bytes, which can hold anything
but "/" and NUL, so no escaping is needed.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

from .scan import Node, Scanner

IS_WINDOWS = os.name == "nt"

REMOTE_SCRIPT = r'''
import os, shutil, stat, sys
from collections import deque
PATH, ONE_FS = %(path)r, %(one_fs)r
out = sys.stdout.buffer
w = out.write
def usage(s):
    b = getattr(s, "st_blocks", None)
    return b * 512 if b is not None else s.st_size
try:
    root = os.path.abspath(os.path.expanduser(PATH)) if PATH else os.path.expanduser("~")
    st = os.stat(root)
    if not stat.S_ISDIR(st.st_mode):
        raise NotADirectoryError(root)
except OSError as e:
    sys.stderr.write("spacegraph: %%s\n" %% e)
    sys.exit(3)
try:
    disk = shutil.disk_usage(root)
except OSError:
    disk = (0, 0, 0)
w(b"H %%d %%d %%d %%d " %% ((usage(st),) + tuple(disk)) + os.fsencode(root) + b"\0")
dev, seen, nid = st.st_dev, set(), 0
q = deque([(0, os.fsencode(root))])
while q:
    pid, p = q.popleft()
    try:
        it = os.scandir(p)
    except OSError:
        w(b"E %%d\0" %% pid)
        continue
    with it:
        for e in it:
            try:
                s = e.stat(follow_symlinks=False)
            except OSError:
                continue
            size = usage(s)
            if stat.S_ISDIR(s.st_mode):
                nid += 1
                # st_dev and st_ino are 0 in DirEntry.stat() on Windows
                if ONE_FS and s.st_dev and s.st_dev != dev:
                    w(b"%%d D %%d %%d " %% (pid, nid, size) + e.name + b"\0")
                else:
                    w(b"%%d d %%d %%d " %% (pid, nid, size) + e.name + b"\0")
                    q.append((nid, p + b"/" + e.name))
            else:
                if s.st_nlink > 1 and s.st_ino:
                    key = (s.st_dev, s.st_ino)
                    if key in seen:
                        size = 0
                    else:
                        seen.add(key)
                w(b"%%d f %%d " %% (pid, size) + e.name + b"\0")
w(b"Z\0")
out.flush()
'''


@dataclass
class RemoteTarget:
    dest: str           # what to hand ssh: host, user@host or an ssh_config alias
    path: str           # folder on the remote machine; "" means the home folder
    port: int | None = None

    def label(self, path: str | None = None) -> str:
        """How to show a remote path to the user, as host:path."""
        p = self.path if path is None else path
        host = f"{self.dest}:{self.port}" if self.port else self.dest
        return f"{host}:{p}"


_SSH_URL = re.compile(r"^ssh://(?P<dest>[^/:]+)(?::(?P<port>\d+))?(?P<path>/.*)?$")
_SCP_LIKE = re.compile(r"^(?P<dest>(?:[^@/\\:\s]+@)?[^/\\:\s]+):(?P<path>.*)$")


def parse_remote(spec: str) -> RemoteTarget | None:
    """Parse "user@host:path", "host:path" or "ssh://user@host[:port]/path".

    Returns None for local paths, including ones that exist locally and
    Windows drive paths such as C:\\Users.
    """
    m = _SSH_URL.match(spec)
    if m:
        port = int(m["port"]) if m["port"] else None
        path = m["path"] or ""
        if path.startswith("/~"):  # ssh://host/~/work means the home folder
            path = path[1:]
        return RemoteTarget(m["dest"], path, port)
    if os.path.exists(spec):
        return None
    m = _SCP_LIKE.match(spec)
    if not m:
        return None
    host = m["dest"].rsplit("@", 1)[-1]
    if len(host) == 1:  # a drive letter, like C:
        return None
    return RemoteTarget(m["dest"], m["path"])


def ssh_args(target: RemoteTarget, batch: bool) -> list[str]:
    """ssh arguments to run python3 on `target`, reading a program from stdin."""
    args = ssh_command()
    if not IS_WINDOWS and args == ["ssh"]:
        # Share one connection, so rescans don't ask for a password again.
        args += ["-o", "ControlMaster=auto", "-o", "ControlPath=~/.ssh/spacegraph-%C",
                 "-o", "ControlPersist=600"]
    if batch:
        args += ["-o", "BatchMode=yes"]
    if target.port:
        args += ["-p", str(target.port)]
    return args + [target.dest, "python3 -"]


class RemoteError(Exception):
    login = False  # True if logging in again (with a password) might help


def ssh_command() -> list[str]:
    """The ssh client to run, as a list; SPACEGRAPH_SSH can name another one."""
    return shlex.split(os.environ.get("SPACEGRAPH_SSH", "ssh"), posix=not IS_WINDOWS)


class RemoteScanner(Scanner):
    """A Scanner that reads its tree from a remote machine over ssh.

    Call connect() first: it starts ssh and waits for the remote side to
    answer, which is when ssh asks for a password if it needs one. Then
    run() reads the tree, normally in a thread.
    """

    def __init__(self, target: RemoteTarget, one_filesystem: bool = True):
        super().__init__(".", one_filesystem)
        self.target = target
        self.root = Node(target.path or "~", True)
        self.root.remote = target
        self._proc: subprocess.Popen | None = None
        self._errfile = None
        self._buf = b""
        self.disk: tuple[int, int, int] | None = None  # total, used, free

    def _args(self, batch: bool) -> list[str]:
        return ssh_args(self.target, batch)

    def connect(self, batch: bool = False) -> None:
        """Start the remote scan and read its header. Raises RemoteError."""
        script = REMOTE_SCRIPT % {"path": self.target.path, "one_fs": self.one_filesystem}
        self._errfile = tempfile.TemporaryFile()
        try:
            self._proc = subprocess.Popen(self._args(batch), stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=self._errfile)
        except OSError as e:
            raise RemoteError(f"could not run ssh: {e}") from e
        try:
            self._proc.stdin.write(script.encode())
            self._proc.stdin.close()
        except OSError:
            pass  # ssh exited early; the error is reported below
        header = self._record()
        if header is None or not header.startswith(b"H "):
            raise RemoteError(self._failure())
        _, size, total, used, free, root = header.split(b" ", 5)
        self.disk = (int(total), int(used), int(free)) if int(total) else None
        self.root.name = os.fsdecode(root) if not IS_WINDOWS else root.decode("utf-8", "replace")
        self.root.size = int(size)
        self.target.path = self.root.name
        self.started = time.monotonic()

    def _failure(self) -> str:
        code = self._proc.wait()
        self._errfile.seek(0)
        err = self._errfile.read().decode("utf-8", "replace").strip()
        lines = [ln for ln in err.splitlines() if not ln.startswith("Warning: Permanently added")]
        err = lines[-1] if lines else ""
        if code == 127 or "python3: not found" in err or "python3: command not found" in err:
            return f"{self.target.dest} has no python3, which spacegraph needs there"
        if err.startswith("spacegraph: "):
            return err[len("spacegraph: "):]
        return err or f"ssh to {self.target.dest} failed (exit status {code})"

    def needs_login(self) -> bool:
        """After a failed batch connect: whether a password might fix it."""
        return self._proc is not None and self._proc.returncode == 255

    def _record(self) -> bytes | None:
        while True:
            i = self._buf.find(b"\0")
            if i >= 0:
                rec, self._buf = self._buf[:i], self._buf[i + 1:]
                return rec
            chunk = self._proc.stdout.read1(1 << 16) if hasattr(self._proc.stdout, "read1") \
                else self._proc.stdout.read(1 << 16)
            if not chunk:
                return None
            self._buf += chunk

    def cancel(self) -> None:
        super().cancel()
        if self._proc and self._proc.poll() is None:
            self._proc.kill()

    def _run(self) -> None:
        if self._proc is None:
            raise RemoteError("connect() first")
        decode = (lambda b: b.decode("utf-8", "replace")) if IS_WINDOWS else os.fsdecode
        dirs: dict[int, Node] = {0: self.root}
        finished = False
        while True:
            rec = self._record()
            if rec is None or self._cancel.is_set():
                break
            if rec == b"Z":
                finished = True
                break
            if rec.startswith(b"E "):
                d = dirs.get(int(rec[2:]))
                if d is not None:
                    d.error = True
                    self.errors += 1
                continue
            pid, kind, rest = rec.split(b" ", 2)
            parent = dirs[int(pid)]
            if kind == b"f":
                size, name = rest.split(b" ", 1)
                node = Node(decode(name), False, parent)
                self.files += 1
            else:
                nid, size, name = rest.split(b" ", 2)
                node = Node(decode(name), True, parent)
                dirs[int(nid)] = node
                node.mount = kind == b"D"
                self.dirs += 1
            size = int(size)
            parent.children.append(node)
            node.size = size
            a = parent
            while a is not None:
                a.size += size
                a.count += 1
                a = a.parent
        if self._proc.poll() is None and not finished:
            self._proc.kill()
        self._proc.wait()
        if not finished and not self._cancel.is_set():
            self.errors += 1
            self.root.error = True
            self.lost = True
        self._errfile.close()

    lost = False  # the connection dropped before the scan finished


DELETE_SCRIPT = r"""
import os, shutil, stat, sys
PATH, ROOT, IS_DIR = %(path)r, %(root)r, %(is_dir)r
def say(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()
def norm(p):
    return os.path.normcase(os.path.realpath(p))
try:
    st = os.lstat(PATH)
except OSError as e:
    say("REFUSED %%s" %% e)
    sys.exit(0)
root = norm(ROOT)
parent = norm(os.path.dirname(PATH))  # the item itself may be a link: never resolve it
sep = os.sep.encode()
if os.path.basename(PATH) in (b"", b".", b"..") or not (
        parent == root or parent.startswith(root.rstrip(sep) + sep)):
    say("REFUSED it is not inside the scanned folder")
    sys.exit(0)
if stat.S_ISDIR(st.st_mode) != IS_DIR:
    say("REFUSED it changed since the scan")
    sys.exit(0)
errors = []
if IS_DIR:
    def failed(func, path, exc):
        errors.append(exc[1] if isinstance(exc, tuple) else exc)
    if sys.version_info >= (3, 12):
        shutil.rmtree(PATH, onexc=failed)
    else:
        shutil.rmtree(PATH, onerror=failed)
else:
    try:
        os.remove(PATH)
    except OSError as e:
        errors.append(e)
if errors:
    say("PARTIAL %%d %%s" %% (len(errors), errors[0]))
else:
    say("OK")
"""


def _fsencode(path: str) -> bytes:
    # Local names were decoded from the remote's bytes; undo that exactly.
    return path.encode("utf-8", "surrogateescape")


def remote_delete(target: RemoteTarget, path: str, root: str, is_dir: bool,
                  batch: bool = True) -> tuple[int, str]:
    """Permanently delete `path` on the remote machine.

    The remote side refuses anything that is not strictly inside `root`, and
    anything whose kind (folder or not) differs from `is_dir`. A symbolic
    link is removed as a link; what it points to is never touched.

    Returns (failures, first error): (0, "") when everything was deleted.
    Raises RemoteError if nothing was deleted (can't connect, refused).
    """
    script = DELETE_SCRIPT % {"path": _fsencode(path), "root": _fsencode(root),
                              "is_dir": is_dir}
    try:
        proc = subprocess.run(ssh_args(target, batch), input=script.encode(),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        raise RemoteError(f"could not run ssh: {e}") from e
    out = proc.stdout.decode("utf-8", "replace").strip()
    if out == "OK":
        return 0, ""
    if out.startswith("PARTIAL "):
        _, count, first = out.split(" ", 2)
        return int(count), first
    if out.startswith("REFUSED "):
        raise RemoteError(f"Not deleted: {out[len('REFUSED '):]}")
    err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
    error = RemoteError(err[-1] if err else f"ssh failed (exit status {proc.returncode})")
    error.login = proc.returncode == 255
    raise error
