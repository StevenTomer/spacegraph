"""spacegraph: a disk-usage treemap for the terminal."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from rich.style import Style
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Label, Static

from .scan import Node, Scanner, fmt_size
from . import __version__
from . import filetypes
from .sizelist import SizeList
from .treemap import DEFAULT_DEPTH, Treemap, type_color

MAX_DEPTH = 12  # one step past this means "no limit"


def open_path(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        cmd = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([cmd, path], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Confirm(ModalScreen[bool]):
    DEFAULT_CSS = """
    Confirm { align: center middle; }
    #dialog { width: 70; height: auto; padding: 1 2; border: thick $error; background: $surface; }
    #dialog Label { width: 100%; margin-bottom: 1; }
    #buttons { height: auto; align: right middle; }
    #buttons Button { margin-left: 2; }
    """
    BINDINGS = [Binding("escape,n", "answer(False)", "Cancel"),
                Binding("y", "answer(True)", "Yes")]

    def __init__(self, message: str, yes: str):
        super().__init__()
        self.message = message
        self.yes = yes

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.message)
            with Horizontal(id="buttons"):
                yield Button("Cancel", id="no")
                yield Button(self.yes, variant="error", id="yes")

    def on_mount(self) -> None:
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_answer(self, value: bool) -> None:
        self.dismiss(value)


class SpacegraphApp(App):
    TITLE = "spacegraph"
    CSS = """
    #crumb, #status { height: 1; padding: 0 1; background: $panel; }
    #main { height: 1fr; }
    #legend { height: 1; padding: 0 1; background: $panel; }
    #legend.-hidden { display: none; }
    """
    BINDINGS = [
        Binding("enter", "zoom_in", "Zoom in"),
        Binding("backspace,escape", "zoom_out", "Zoom out"),
        Binding("left", "move(-1, 0)", show=False),
        Binding("right", "move(1, 0)", show=False),
        Binding("up", "move(0, -1)", show=False),
        Binding("down", "move(0, 1)", show=False),
        Binding("plus,equals_sign", "depth(1)", "Deeper"),
        Binding("minus", "depth(-1)", "Shallower"),
        Binding("l", "toggle_list", "List"),
        Binding("c", "toggle_colors", "Colors"),
        Binding("o", "open", "Open"),
        Binding("d", "trash", "Trash"),
        Binding("r", "rescan", "Rescan"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, path: str, one_filesystem: bool = True, depth: int = DEFAULT_DEPTH,
                 show_list: bool = False, color_mode: str = "depth"):
        super().__init__()
        self.color_mode = color_mode
        self.one_filesystem = one_filesystem
        self.depth = depth
        self.show_list = show_list
        self.scanner = Scanner(path, one_filesystem)
        self.root = self.scanner.root
        self.rescan_target: Node | None = None

    def compose(self) -> ComposeResult:
        yield Static(id="crumb")
        with Horizontal(id="main"):
            yield Treemap(id="map")
            yield SizeList(id="list", classes="" if self.show_list else "-hidden")
        yield Static(id="legend", classes="" if self.color_mode == "type" else "-hidden")
        yield Static(id="status")
        yield Footer()

    @property
    def map(self) -> Treemap:
        return self._map

    @property
    def list(self) -> SizeList:
        return self._list

    @property
    def list_visible(self) -> bool:
        return not self.list.has_class("-hidden")

    def on_mount(self) -> None:
        self._map = self.query_one(Treemap)
        self._list = self.query_one(SizeList)
        # Looked up once: timers can fire while the screen is being torn down.
        self._crumb = self.query_one("#crumb", Static)
        self._status = self.query_one("#status", Static)
        self._legend = self.query_one("#legend", Static)
        self.map.max_depth = self.depth
        self.map.color_mode = self.list.color_mode = self.color_mode
        self._ticks = 0
        self._legend_cache: dict[int, tuple[Node, list[int]]] = {}
        # While the first scan grows the tree, totals would go stale at once.
        self.map.summarize_types = False
        self.map.focus()
        self._start_scan(self.scanner, None)
        self.set_interval(0.3, self._tick)
        self._set_view(self.root)

    def _set_view(self, node: Node, select: Node | None = None) -> None:
        """Show `node` in the map and the list, optionally selecting one item."""
        self.map.show(node)
        if select is not None:
            self.map.select(select)
        self._refresh_list()
        self._update_legend()
        self._update_crumb()
        self._update_status()

    def on_resize(self) -> None:
        self.call_after_refresh(self._update_legend)  # it may now fit, or not

    def _update_legend(self, fresh: bool = False) -> None:
        """Show per-type totals for the view, summed in a thread and cached."""
        if self.color_mode != "type":
            return
        view = self.map.view
        cached = self._legend_cache.get(id(view))
        if cached is not None and not fresh and cached[0] is view:
            self._show_legend(view, cached[1])
        else:
            self._sum_types(view)

    @work(thread=True, exclusive=True, group="legend")
    def _sum_types(self, view: Node) -> None:
        sums = filetypes.totals(view)
        self.call_from_thread(self._types_summed, view, sums)

    def _types_summed(self, view: Node, sums: list[int]) -> None:
        if not self.scanning:
            self._legend_cache[id(view)] = (view, sums)
        if view is self.map.view:
            self._show_legend(view, sums)

    def _show_legend(self, view: Node, sums: list[int]) -> None:
        legend = self._legend
        total = sum(sums) or 1
        order = [i for i in sorted(range(len(sums)), key=lambda i: -sums[i]) if sums[i]]

        def build(percent: bool) -> Text:
            t = Text()
            for i in order:
                if t:
                    t.append("   ")
                t.append("■ ", style=Style(color=type_color(i)))
                t.append(filetypes.NAMES[i], style="bold")
                t.append(f" {fmt_size(sums[i])}")
                if percent:
                    t.append(f" {100 * sums[i] / total:.0f}%")
            return t

        t = build(percent=True)
        if t.cell_len > legend.size.width - 2:
            t = build(percent=False)
        legend.update(t)

    def _refresh_list(self) -> None:
        if self.list_visible:
            self.list.show(self.map.view)
            self.list.show_node(self.map.selected)

    # ---- scanning ---------------------------------------------------------

    @property
    def scanning(self) -> bool:
        return not self.scanner.done

    def _start_scan(self, scanner: Scanner, target: Node | None) -> None:
        self.scanner = scanner
        self.rescan_target = target
        self._scan(scanner)

    @work(thread=True, exclusive=True, group="scan")
    def _scan(self, scanner: Scanner) -> None:
        scanner.run()
        self.call_from_thread(self._scan_finished, scanner)

    def _scan_finished(self, scanner: Scanner) -> None:
        target = self.rescan_target
        if target is not None:
            target.replace_contents(scanner.root)
            self.rescan_target = None
        self.map.hover = self.map.selected = None
        self._legend_cache.clear()
        self.map.clear_type_cache()
        self.map.summarize_types = True
        self.map.relayout()
        self._refresh_list()
        self._update_legend()
        self._update_crumb()
        self._update_status()
        msg = f"Scanned {scanner.files:,} files in {scanner.dirs:,} folders in {scanner.elapsed:.1f}s"
        if scanner.errors:
            msg += f" ({scanner.errors:,} unreadable)"
        self.notify(msg)

    def _tick(self) -> None:
        if not self.screen.is_attached:
            return
        if self.scanning and self.rescan_target is None:
            self.map.relayout()
            self._refresh_list()
            self._ticks += 1
            if self._ticks % 5 == 0:  # summing every file is the slow part
                self._update_legend(fresh=True)
        self._update_crumb()

    # ---- status lines -----------------------------------------------------

    def _update_crumb(self) -> None:
        view = self.map.view
        t = Text()
        t.append(view.path(), style="bold")
        t.append(f"  {fmt_size(view.size)}  {view.count:,} items")
        depth = self.map.max_depth
        t.append(f"  depth {depth if depth else 'all'}", style="dim")
        if self.scanning:
            s = self.scanner
            t.append(f"  scanning… {s.files:,} files, {s.dirs:,} folders, {s.elapsed:.0f}s",
                     style="italic yellow")
        self._crumb.update(t)

    def _update_status(self) -> None:
        n = self.map.hover or self.map.selected
        t = Text()
        if n is None:
            t.append("Hover or click a box · double-click or Enter to zoom · arrows to move",
                     style="dim")
        else:
            view = self.map.view
            pct = 100 * n.size / view.size if view.size else 0
            if n.other:
                t.append(f"{n.other:,} smaller items in {n.parent.path()}")
            else:
                t.append(n.path() + (os.sep if n.is_dir else ""), style="bold")
            t.append(f"  {fmt_size(n.size)}  {pct:.1f}%")
            if n.is_dir:
                t.append(f"  {n.count:,} items")
            elif not n.other:
                cat = filetypes.category_of(n.name)
                t.append(f"  {filetypes.NAMES[cat]}", style=Style(color=type_color(cat)))
            if n.error:
                t.append("  unreadable", style="red")
            if n.mount:
                t.append("  other filesystem (r to scan it)", style="yellow")
        self._status.update(t)

    def on_treemap_hover_changed(self, event: Treemap.HoverChanged) -> None:
        self._update_status()

    def on_treemap_selection_changed(self, event: Treemap.SelectionChanged) -> None:
        self._update_status()
        if self.list_visible:
            self.list.show_node(event.node)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        # Only the user moving through the list drives the selection; cursor moves
        # made while rebuilding the list or following the map do not.
        if not self.list.has_focus or event.cursor_row != self.list.cursor_row:
            return  # not from the user, or stale: the cursor has moved on since
        node = self.list.node_for_key(event.row_key)
        sel = self.map.selected
        # Keep a deeper selection inside this row's item; otherwise follow the list.
        if node is not None and not (sel is not None and sel.is_within(node)):
            self.map.select(node)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        node = self.list.node_for_key(event.row_key)
        if node is not None and node.is_dir:
            self._zoom_to(node)

    def on_treemap_zoom_requested(self, event: Treemap.ZoomRequested) -> None:
        self._zoom_to(event.node)

    # ---- actions ----------------------------------------------------------

    def _target(self) -> Node | None:
        return self.map.selected or self.map.hover

    def _zoom_to(self, node: Node) -> None:
        if not node.is_dir or node.other:
            node = node.parent
        if node is None or node is self.map.view:
            return
        self._set_view(node)

    def action_zoom_in(self) -> None:
        node = self._target()
        if node is not None:
            self._zoom_to(node)

    def action_zoom_out(self) -> None:
        view = self.map.view
        if view.parent is not None:
            self._set_view(view.parent, select=view)

    def action_depth(self, delta: int) -> None:
        depth = self.map.max_depth
        if depth == 0:  # unlimited
            if delta > 0:
                return
            depth = MAX_DEPTH + 1
        depth += delta
        self.map.max_depth = 0 if depth > MAX_DEPTH else max(1, depth)
        self.map.relayout()
        self._update_crumb()

    def action_toggle_colors(self) -> None:
        self.color_mode = "type" if self.color_mode == "depth" else "depth"
        self.map.color_mode = self.list.color_mode = self.color_mode
        self._legend.set_class(self.color_mode != "type", "-hidden")
        self.map.relayout()
        self._refresh_list()
        self._update_legend()

    def action_toggle_list(self) -> None:
        lst = self.list
        lst.toggle_class("-hidden")
        if self.list_visible:
            self._refresh_list()
            lst.focus()
        else:
            self.map.focus()

    def action_move(self, dx: int, dy: int) -> None:
        self.map.move_selection(dx, dy)

    def action_open(self) -> None:
        node = self._target()
        if node is None:
            return
        path = node.parent.path() if node.other else node.path()
        try:
            open_path(path)
        except OSError as e:
            self.notify(f"Could not open {path}: {e}", severity="error")

    def action_trash(self) -> None:
        node = self._target()
        if node is None or node.other:
            return
        if self.scanning:
            self.notify("Wait for the scan to finish first.", severity="warning")
            return
        if node.parent is None:
            self.notify("Can't trash the folder being scanned.", severity="warning")
            return
        what = f"{node.count:,} items, " if node.is_dir else ""
        message = f"Move to trash?\n\n{node.path()}\n({what}{fmt_size(node.size)})"

        def done(yes: bool | None) -> None:
            if yes:
                self._trash(node)

        self.push_screen(Confirm(message, "Move to trash"), done)

    @work(thread=True, group="trash")
    def _trash(self, node: Node) -> None:
        from send2trash import send2trash
        try:
            send2trash(node.path())
        except Exception as e:  # noqa: BLE001 - report anything to the user
            self.call_from_thread(self.notify, f"Could not trash {node.name}: {e}",
                                  severity="error")
            return
        self.call_from_thread(self._removed, node)

    def _removed(self, node: Node) -> None:
        view = self.map.view
        if view.is_within(node):
            view = node.parent
        node.detach()
        self._legend_cache.clear()
        self.map.clear_type_cache()
        self._set_view(view)
        self.notify(f"Moved {node.name} to trash ({fmt_size(node.size)})")

    def action_rescan(self) -> None:
        if self.scanning:
            self.notify("A scan is already running.", severity="warning")
            return
        view = self.map.view
        self._start_scan(Scanner(view.path(), self.one_filesystem), view)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="spacegraph",
                                 description="Show disk usage as a treemap.")
    ap.add_argument("path", nargs="?", default=".",
                    help="folder to scan (default: the current folder)")
    ap.add_argument("-d", "--depth", type=int, default=DEFAULT_DEPTH, metavar="N",
                    help=f"folder levels to draw, 0 for all (default: {DEFAULT_DEPTH}; "
                         "change it with + and - while running)")
    ap.add_argument("-l", "--list", action="store_true",
                    help="start with the sorted list panel open (toggle it with l)")
    ap.add_argument("-c", "--color", choices=["depth", "type"], default="depth",
                    help="color boxes by folder depth or by file type "
                         "(default: depth; switch with c while running)")
    ap.add_argument("-x", "--cross-filesystems", action="store_true",
                    help="also descend into other mounted filesystems")
    ap.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.path):
        ap.error(f"not a folder: {args.path}")
    if args.depth < 0:
        ap.error("--depth must be 0 or more")
    SpacegraphApp(args.path, one_filesystem=not args.cross_filesystems,
                  depth=min(args.depth, MAX_DEPTH) if args.depth else 0,
                  show_list=args.list, color_mode=args.color).run()


if __name__ == "__main__":
    main()
