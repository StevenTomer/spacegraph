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


def make_flat(tmp_path):
    for i, d in enumerate(("small", "large", "medium")):
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.bin").write_bytes(os.urandom(50_000 * (1 + 2 * (i == 1) + (i == 2))))
    (tmp_path / "file.txt").write_bytes(os.urandom(10_000))
    return tmp_path


async def test_list_panel(tmp_path):
    from spacegraph.sizelist import SizeList
    app = SpacegraphApp(str(make_flat(tmp_path)))
    async with app.run_test(size=(120, 30)) as pilot:
        tm = await scanned(app, pilot)
        lst = app.query_one(SizeList)
        assert not app.list_visible
        await pilot.press("l")
        await pilot.pause(0.1)
        assert app.list_visible and lst.has_focus
        names = [lst.node_for_key(k).name for k in lst.rows]
        assert names == ["large", "medium", "small", "file.txt"]  # largest first
        # Moving through the list selects in the map.
        await pilot.press("down")
        await pilot.pause(0.1)
        assert tm.selected.name == "medium"
        # Enter on a folder zooms into it, and the list follows.
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert tm.view.name == "medium"
        assert [lst.node_for_key(k).name for k in lst.rows] == ["x.bin"]
        # Zooming out keeps the folder we came from selected in both.
        await pilot.press("backspace")
        await pilot.pause(0.1)
        assert tm.view is app.root and tm.selected.name == "medium"
        assert lst.node_at_cursor().name == "medium"
        # Selecting in the map moves the list cursor, including for deeper items.
        small = next(c for c in app.root.children if c.name == "small")
        tm.select(small.children[0])
        await pilot.pause(0.1)
        assert lst.node_at_cursor() is small
        assert tm.selected is small.children[0]  # the deeper selection is kept
        # The map shrinks to make room, and gets it back when the list is hidden.
        assert tm.size.width < 100
        await pilot.press("escape")  # back to the root is a no-op; list stays
        await pilot.press("l")
        await pilot.pause(0.1)
        assert not app.list_visible and tm.size.width == 120


def test_bar():
    from spacegraph.sizelist import bar
    assert bar(1.0, 4) == "████"
    assert bar(0.0, 4) == "    "
    assert bar(0.5, 4) == "██  "
    assert bar(0.5 + 1 / 32, 4) == "██▏ "


async def test_list_cursor_stays_at_top_without_selection(tmp_path):
    app = SpacegraphApp(str(make_flat(tmp_path)), show_list=True)
    async with app.run_test(size=(120, 30)) as pilot:
        await scanned(app, pilot)
        app.list.show(app.root)  # as a scan tick would, after sizes change
        app._refresh_list()
        await pilot.pause(0.1)
        assert app.list.cursor_row == 0 and app.map.selected is None


async def test_color_by_type(tmp_path):
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "clip.mp4").write_bytes(os.urandom(300_000))
    (tmp_path / "notes.txt").write_bytes(os.urandom(100_000))
    app = SpacegraphApp(str(tmp_path), show_list=True)
    async with app.run_test(size=(120, 30)) as pilot:
        tm = await scanned(app, pilot)
        legend = app.query_one("#legend")
        assert not legend.display
        clip = tm.view.children[0] if tm.view.children[0].name == "media" else tm.view.children[1]
        clip = clip.children[0]
        x0, y0, _, _ = tm._rects[id(clip)][1]
        await pilot.press("c")
        await pilot.pause(0.3)
        assert tm.color_mode == "type" and app.list.color_mode == "type"
        assert legend.display
        text = str(legend.render())
        assert text.index("video") < text.index("document")  # largest first
        # The video file's frame now uses the video hue; its folder is gray.
        key = tm._keys[y0][x0]
        assert key[:2] == (0.00, 1.0)
        media = clip.parent
        mx, my, _, _ = tm._rects[id(media)][1]
        assert tm._keys[my][mx][1] == 0.0
        await pilot.press("c")
        await pilot.pause(0.1)
        assert tm.color_mode == "depth" and not legend.display


async def test_collapsed_boxes_take_their_main_type(tmp_path):
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    for i in range(3):
        (deep / f"song{i}.mp3").write_bytes(os.urandom(100_000))
    (deep / "cover.jpg").write_bytes(os.urandom(20_000))
    (tmp_path / "other.txt").write_bytes(os.urandom(40_000))
    app = SpacegraphApp(str(tmp_path), depth=1, color_mode="type")
    async with app.run_test(size=(100, 30)) as pilot:
        tm = await scanned(app, pilot)
        a = next(c for c in app.root.children if c.name == "a")
        x0, y0, _, _ = tm._rects[id(a)][1]
        h, sat, kind, _ = tm._keys[y0][x0]
        assert kind == "sum" and h == 0.83 and sat > 0  # audio, the bulk of "a"
        assert tm.type_sums(a)[1] == sum(c.size for c in a.children[0].children[0].children
                                         if c.name.endswith(".mp3"))
        await pilot.press("plus", "plus", "plus")  # expanded folders turn gray
        await pilot.pause(0.1)
        x0, y0, _, _ = tm._rects[id(a)][1]
        assert tm._keys[y0][x0][1] == 0.0


def test_disk_bar():
    from spacegraph.app import disk_bar
    plain = lambda part, used: disk_bar(part, used, 8).plain
    assert plain(0.0, 0.0) == "░" * 8
    assert plain(0.5, 0.75) == "██████░░"  # 4 this folder, 2 other used, 2 free
    bar = disk_bar(0.001, 0.5, 8)
    assert bar.plain == "████░░░░" and bar.spans[0].end == 1  # a tiny folder still shows
    assert plain(1.0, 1.0) == "█" * 8


async def test_crumb_compares_folder_with_disk(tmp_path):
    import shutil
    (tmp_path / "f.bin").write_bytes(os.urandom(10_000))
    app = SpacegraphApp(str(tmp_path))
    async with app.run_test(size=(140, 24)) as pilot:
        await scanned(app, pilot)
        crumb = str(app._crumb.render())
        total = shutil.disk_usage(str(tmp_path)).total
        from spacegraph.scan import fmt_size
        assert f"of {fmt_size(total)} disk" in crumb and "free" in crumb
