"""Side panel: the current view's contents, largest first."""
from __future__ import annotations

from rich.text import Text
from textual.widgets import DataTable

from rich.style import Style

from .filetypes import category_of
from .scan import Node, fmt_size
from .treemap import _clean, fit, type_color

MAX_ROWS = 2000
BAR_WIDTH = 8
BLOCKS = " ▏▎▍▌▋▊▉█"


def bar(fraction: float, width: int = BAR_WIDTH) -> str:
    eighths = round(max(0.0, min(fraction, 1.0)) * width * 8)
    full, part = divmod(eighths, 8)
    return ("█" * full + (BLOCKS[part] if part else "")).ljust(width)


class SizeList(DataTable):
    DEFAULT_CSS = """
    SizeList { width: 56; height: 1fr; border-left: tall $panel-lighten-2; }
    SizeList.-hidden { display: none; }
    """

    NAME_WIDTH = 24

    def __init__(self, **kwargs):
        super().__init__(cursor_type="row", zebra_stripes=True, **kwargs)
        self.view: Node | None = None
        self.color_mode = "depth"
        self._row_nodes: dict[str, Node] = {}

    def on_mount(self) -> None:
        self.add_column("Name", width=self.NAME_WIDTH, key="name")
        self.add_column("Size", width=6, key="size")
        self.add_column("%", width=5, key="pct")
        self.add_column("", width=BAR_WIDTH, key="bar")

    def show(self, view: Node) -> None:
        """Fill the list with `view`'s children, largest first.

        The cursor goes back to the top: callers move it with show_node().
        """
        self.view = view
        kids = sorted(list(view.children), key=lambda c: c.size, reverse=True)
        total = view.size or 1
        largest = kids[0].size if kids and kids[0].size else 1
        self.clear()
        self._row_nodes = {}
        for c in kids[:MAX_ROWS]:
            key = str(id(c))
            self._row_nodes[key] = c
            name = _clean(c.name) + ("/" if c.is_dir else "")
            if c.is_dir:
                style = Style(bold=True, color="red" if c.error else None)
            elif self.color_mode == "type":
                style = Style(color=type_color(category_of(c.name)))
            else:
                style = Style()
            self.add_row(
                Text(fit(name, self.NAME_WIDTH), style=style),
                Text(fmt_size(c.size), justify="right"),
                Text(f"{100 * c.size / total:.1f}", justify="right"),
                Text(bar(c.size / largest), style="cyan"),
                key=key,
            )
        if len(kids) > MAX_ROWS:
            rest = kids[MAX_ROWS:]
            self.add_row(Text(f"+{len(rest):,} more", style="dim"),
                         Text(fmt_size(sum(c.size for c in rest)), justify="right"), "", "")

    def node_for_key(self, key) -> Node | None:
        return self._row_nodes.get(getattr(key, "value", key))

    def node_at_cursor(self) -> Node | None:
        if not self.row_count:
            return None
        try:
            key = self.coordinate_to_cell_key(self.cursor_coordinate).row_key.value
        except Exception:  # noqa: BLE001 - cursor out of range
            return None
        return self._row_nodes.get(key)

    def show_node(self, node: Node | None) -> None:
        """Move the cursor to the row holding `node` (or the child of the view containing it)."""
        while node is not None and node.parent is not self.view:
            node = node.parent
        if node is None or node.other:
            return
        key = str(id(node))
        if key in self._row_nodes and self.node_at_cursor() is not node:
            self.move_cursor(row=self.get_row_index(key))
