import os
import sys

import pytest

from spacegraph import remote
from spacegraph.remote import RemoteError, RemoteScanner, RemoteTarget, parse_remote
from spacegraph.scan import IS_WINDOWS, Scanner

FAKE_SSH = os.path.join(os.path.dirname(__file__), "fake_ssh.py")


@pytest.fixture(autouse=True)
def fake_ssh(monkeypatch):
    monkeypatch.setattr(remote, "ssh_command", lambda: [sys.executable, FAKE_SSH])
    monkeypatch.delenv("FAKE_SSH_MODE", raising=False)


def test_parse_remote(tmp_path, monkeypatch):
    assert parse_remote("me@example.org:~/work") == RemoteTarget("me@example.org", "~/work")
    assert parse_remote("example.org:/srv") == RemoteTarget("example.org", "/srv")
    assert parse_remote("myalias:") == RemoteTarget("myalias", "")
    assert parse_remote("ssh://me@example.org:2222/srv/data") == \
        RemoteTarget("me@example.org", "/srv/data", 2222)
    assert parse_remote("ssh://example.org/~/work") == RemoteTarget("example.org", "~/work")
    assert parse_remote("ssh://example.org") == RemoteTarget("example.org", "")
    assert parse_remote("C:\\Users\\me") is None  # a Windows drive, not a host
    assert parse_remote("C:/Users") is None
    assert parse_remote("/home/me") is None
    assert parse_remote("relative/dir") is None
    # A local folder whose name has a colon is not mistaken for a host.
    if not IS_WINDOWS:
        (tmp_path / "odd:name").mkdir()
        monkeypatch.chdir(tmp_path)
        assert parse_remote("odd:name") is None


def test_label():
    assert RemoteTarget("me@h", "/srv").label() == "me@h:/srv"
    assert RemoteTarget("h", "/srv", 2222).label("/srv/x") == "h:2222:/srv/x"


def make_tree(root):
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "big.bin").write_bytes(os.urandom(120_000))
    (root / "a" / "b" / "name with spaces.txt").write_text("hi")
    (root / "top.bin").write_bytes(os.urandom(30_000))
    (root / "empty").mkdir()
    if not IS_WINDOWS:
        (root / "new\nline").write_text("x")
        os.symlink(root / "a", root / "link")
    return root


def flatten(node, prefix=""):
    out = {}
    for c in node.children:
        key = prefix + "/" + c.name
        out[key] = (c.is_dir, c.size, c.count)
        out.update(flatten(c, key))
    return out


def test_remote_scan_matches_local(tmp_path):
    root = make_tree(tmp_path)
    local = Scanner(str(root))
    local.run()
    rs = RemoteScanner(RemoteTarget("fakehost", str(root)))
    rs.connect()
    rs.run()
    assert rs.done and not rs.lost and rs.errors == 0
    assert os.path.normcase(rs.root.name) == os.path.normcase(os.path.abspath(str(root)))
    assert (rs.files, rs.dirs) == (local.files, local.dirs)
    assert rs.root.size == local.root.size and rs.root.count == local.root.count
    assert flatten(rs.root) == flatten(local.root)
    assert rs.root.remote is not None
    a = next(c for c in rs.root.children if c.name == "a")
    assert a.path() == rs.root.name.rstrip("/") + "/a"  # remote paths always use "/"


def test_home_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    rs = RemoteScanner(RemoteTarget("fakehost", ""))
    rs.connect()
    rs.run()
    assert os.path.normcase(rs.root.name) == os.path.normcase(str(tmp_path))


def test_missing_folder(tmp_path):
    rs = RemoteScanner(RemoteTarget("fakehost", str(tmp_path / "nope")))
    with pytest.raises(RemoteError, match="No such file|cannot find"):
        rs.connect()


def test_no_python(monkeypatch):
    monkeypatch.setenv("FAKE_SSH_MODE", "nopython")
    with pytest.raises(RemoteError, match="has no python3"):
        RemoteScanner(RemoteTarget("fakehost", "")).connect()


def test_auth_failure(monkeypatch):
    monkeypatch.setenv("FAKE_SSH_MODE", "auth")
    rs = RemoteScanner(RemoteTarget("fakehost", ""))
    with pytest.raises(RemoteError, match="Permission denied"):
        rs.connect(batch=True)
    assert rs.needs_login()


def test_connection_lost(monkeypatch, tmp_path):
    for i in range(300):
        (tmp_path / f"f{i:03}.bin").write_bytes(b"x" * 100)
    monkeypatch.setenv("FAKE_SSH_MODE", "drop")
    rs = RemoteScanner(RemoteTarget("fakehost", str(tmp_path)))
    rs.connect()
    rs.run()
    assert rs.lost and rs.root.error and 0 < rs.files < 300


async def test_app_with_remote_folder(tmp_path):
    from spacegraph.app import SpacegraphApp
    from spacegraph.treemap import Treemap
    root = make_tree(tmp_path)
    rs = RemoteScanner(RemoteTarget("me@fakehost", str(root)))
    rs.connect()
    app = SpacegraphApp(rs)
    async with app.run_test(size=(100, 30)) as pilot:
        while not app.scanner.done:
            await pilot.pause(0.05)
        await pilot.pause(0.1)
        tm = app.query_one(Treemap)
        assert "me@fakehost:" in str(app._crumb.render())
        assert "me@fakehost:" in tm.as_text()  # the root box is labeled host:path
        a = next(c for c in app.root.children if c.name == "a")
        assert app.display(a).startswith("me@fakehost:") and app.display(a).endswith("/a")
        # Trash and open are refused, and nothing is deleted.
        tm.select(a)
        await pilot.press("d")
        await pilot.pause(0.1)
        assert len(app.screen_stack) == 1 and (root / "a").exists()
        # Rescanning a folder runs a fresh remote scan and merges it in.
        (root / "a" / "added.bin").write_bytes(os.urandom(50_000))
        before = app.root.size
        tm.show(a)
        await pilot.press("r")
        while app.scanning:
            await pilot.pause(0.05)
        await pilot.pause(0.1)
        assert "added.bin" in {c.name for c in a.children}
        assert app.root.size > before


def test_remote_reports_its_disk(tmp_path):
    import shutil
    rs = RemoteScanner(RemoteTarget("fakehost", str(tmp_path)))
    rs.connect()
    rs.run()
    total, _, _ = shutil.disk_usage(str(tmp_path))
    assert rs.disk is not None and rs.disk[0] == total
