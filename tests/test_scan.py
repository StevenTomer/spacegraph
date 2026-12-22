import os

import pytest

from spacegraph.scan import IS_WINDOWS, Scanner, disk_usage, fmt_size


def make_tree(tmp_path):
    """Returns (path, has_symlink)."""
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "big.bin").write_bytes(os.urandom(200_000))
    (tmp_path / "a" / "b" / "small.txt").write_text("hi")
    (tmp_path / "top.bin").write_bytes(os.urandom(50_000))
    os.link(tmp_path / "top.bin", tmp_path / "hardlink.bin")
    try:
        os.symlink(tmp_path / "a", tmp_path / "loop", target_is_directory=True)
        has_symlink = True
    except OSError:  # Windows without symlink privilege
        has_symlink = False
    return tmp_path, has_symlink


def own_size(path):
    return disk_usage(os.stat(path))


def test_scan_totals(tmp_path):
    path, has_symlink = make_tree(tmp_path)
    s = Scanner(str(path))
    s.run()
    root = s.root
    assert s.done and s.dirs == 2
    assert s.files == 4 + has_symlink  # a symlink counts as a file
    by_name = {c.name: c for c in root.children}
    if has_symlink:
        assert not by_name["loop"].is_dir
    assert by_name["a"].size >= 200_000
    assert root.size == sum(c.size for c in root.children) + own_size(path)
    assert root.count == 6 + has_symlink


@pytest.mark.skipif(IS_WINDOWS, reason="hard links are not detected on Windows")
def test_hardlink_counted_once(tmp_path):
    path, _ = make_tree(tmp_path)
    s = Scanner(str(path))
    s.run()
    by_name = {c.name: c for c in s.root.children}
    assert min(by_name["top.bin"].size, by_name["hardlink.bin"].size) == 0


def test_detach_and_replace(tmp_path):
    path, has_symlink = make_tree(tmp_path)
    s = Scanner(str(path))
    s.run()
    a = next(c for c in s.root.children if c.name == "a")
    big = next(c for c in a.children if c.name == "big.bin")
    before, count = s.root.size, s.root.count
    big.detach()
    assert s.root.size == before - big.size and s.root.count == count - 1

    (path / "a" / "new.bin").write_bytes(os.urandom(100_000))
    s2 = Scanner(a.path())
    s2.run()
    a.replace_contents(s2.root)
    assert {c.name for c in a.children} == {"b", "big.bin", "new.bin"}
    assert s.root.size == sum(c.size for c in s.root.children) + own_size(path)


def test_fmt_size():
    assert fmt_size(512) == "512B"
    assert fmt_size(1536) == "1.5K"
    assert fmt_size(200 * 1024**3) == "200G"
