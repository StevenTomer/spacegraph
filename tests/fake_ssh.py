"""Stands in for ssh in the tests: runs the "remote" side on this machine.

FAKE_SSH_MODE picks a failure to imitate: auth, nopython or drop.
"""
import io
import os
import sys

mode = os.environ.get("FAKE_SSH_MODE", "")
if mode == "auth":
    sys.stderr.write("me@host: Permission denied (publickey).\n")
    sys.exit(255)
if mode == "nopython":
    sys.stderr.write("bash: line 1: python3: command not found\n")
    sys.exit(127)

script = sys.stdin.read()
if mode == "drop":  # the connection dies halfway through the scan
    real = sys.stdout
    sys.stdout = io.TextIOWrapper(io.BytesIO())
    try:
        exec(compile(script, "<remote>", "exec"), {"__name__": "__main__"})
    except SystemExit:
        pass
    data = sys.stdout.buffer.getvalue()
    real.buffer.write(data[: len(data) // 2])
    real.flush()
    sys.exit(255)
exec(compile(script, "<remote>", "exec"), {"__name__": "__main__"})
