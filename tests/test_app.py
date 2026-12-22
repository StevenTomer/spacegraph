import os
import re

import pytest

from spacegraph.app import SpacegraphApp, main
from spacegraph.scan import Node
from spacegraph.treemap import Treemap


async def scanned(app, pilot):
    while not app.scanner.done:
        await pilot.pause(0.05)
    await pilot.pause(0.1)
    return app.query_one(Treemap)


async def test_app_renders_and_zooms(tmp_path):
    for d in ("alpha", "beta", "gamma"):
        (tmp_path / d).mkdir()
        for i in range(5):
            (tmp_path / d / f"f{i}.bin").write_bytes(os.urandom(20_000 * (i + 1)))
    (tmp_path / "日本語ファイル.bin").write_bytes(os.urandom(150_000))
    app = SpacegraphApp(str(tmp_path))
    async with app.run_test(size=(100, 30)) as pilot:
        tm = await scanned(app, pilot)
        text = tm.as_text()
        assert "alpha/" in text and "日本語" in text
        for y in range(tm.size.height):
            assert tm.render_line(y).cell_length == tm.size.width
        alpha = next(c for c in app.root.children if c.name == "alpha")
        tm.select(alpha)
        await pilot.press("enter")
        assert tm.view is alpha
        assert "f4.bin" in tm.as_text()
        await pilot.press("backspace")
        assert tm.view is app.root
        await pilot.press("right", "down", "left", "up")


def make_deep(tmp_path, levels=6):
    d = tmp_path
    for i in range(levels):
        d = d / f"level{i}"
        d.mkdir()
        (d / f"data{i}.bin").write_bytes(os.urandom(100_000))
    return tmp_path


async def test_depth_limit(tmp_path):
    app = SpacegraphApp(str(make_deep(tmp_path)), depth=2)
    async with app.run_test(size=(120, 40)) as pilot:
        tm = await scanned(app, pilot)
        text = tm.as_text()
        assert "level1/" in text and "level2/" not in text
        assert re.search(r"\d+ items", text)  # the hidden contents are summarized
        await pilot.press("plus")
        assert tm.max_depth == 3 and "level2/" in tm.as_text()
        await pilot.press("minus", "minus", "minus")
        assert tm.max_depth == 1  # never below one level
        for _ in range(12):
            await pilot.press("plus")
        assert tm.max_depth == 0 and "level5/" in tm.as_text()  # 0 means all


def test_labels_never_unreadable():
    tm = Treemap()
    node = Node("a_rather_long_folder_name", True, Node("/", True))
    node.size = 123456
    assert tm._label(node, 40) == " a_rather_long_folder_name/ 121K "
    assert tm._label(node, 10) == " a_rathe… "
    assert tm._label(node, 5) == ""  # would be "a…": no label at all
    other = Node("", False, node)
    other.size, other.other = 5000, 312
    assert tm._label(other, 30) == " +312 small 4.9K "
    assert tm._label(other, 6) == " +312 "
    assert tm._label(other, 4) == ""


async def test_no_bare_ellipsis_labels():
    import pathlib
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for i in range(60):
            (root / f"file_with_a_long_name_{i:02}.bin").write_bytes(os.urandom(1000 * (i + 1)))
        app = SpacegraphApp(tmp)
        async with app.run_test(size=(60, 20)) as pilot:
            tm = await scanned(app, pilot)
            text = tm.as_text()
            assert not re.search(r"╭ …+ ", text)
            assert not re.search(r"╭ .… ", text)


def test_cli_defaults_to_current_folder(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(SpacegraphApp, "run", lambda self: seen.setdefault("root", self.root.name))
    main([])
    assert seen["root"] == str(tmp_path)


def test_cli_rejects_missing_folder(tmp_path):
    with pytest.raises(SystemExit):
        main([str(tmp_path / "nope")])
