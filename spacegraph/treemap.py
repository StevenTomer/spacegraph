"""The treemap widget: nested squarified boxes drawn in character cells."""
from __future__ import annotations

import colorsys
from functools import lru_cache

from rich.cells import cell_len
from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from .filetypes import OTHER, category_of, hue_sat, totals
from .scan import Node, fmt_size
from .squarify import squarify

MIN_AREA = 4         # children smaller than this many cells are lumped together
MAX_CHILDREN = 400   # most boxes drawn for one directory
CELL_ASPECT = 2.0    # a terminal cell is about twice as tall as it is wide
MIN_NAME = 3         # fewest name characters worth showing in a truncated label
DEFAULT_DEPTH = 4    # levels drawn below the view; 0 means no limit

HUES = [0.58, 0.36, 0.10, 0.78, 0.00, 0.48, 0.20, 0.90]

# Cell roles
BORDER, LABEL, FILL = "B", "L", "F"
# Highlight states
NORMAL, HOVER, SELECTED = 0, 1, 2


def _rgb(h: float, l: float, s: float) -> Color:
    r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(l, 1.0)), s)
    return Color.from_rgb(int(r * 255), int(g * 255), int(b * 255))


@lru_cache(maxsize=None)
def style_for(key: tuple | None, state: int) -> Style:
    if key is None:
        return Style()
    h, sat, kind, role = key  # sat scales saturation: 0 gives grays
    # "sum": a folder or "+N small" block colored by the file type filling it most
    bg_l, bg_s = {"dir": (0.16, 0.35), "file": (0.30, 0.40),
                  "sum": (0.22, 0.40)}.get(kind, (0.13, 0.12))
    bg_s *= sat
    if state == HOVER:
        bg_l += 0.10
    elif state == SELECTED:
        bg_l += 0.07
    bold = False
    if role == BORDER:
        fg = _rgb(h, 0.60, 0.50 * sat)
    elif role == LABEL:
        fg = _rgb(h, 0.88, 0.60 * sat) if kind != "other" else _rgb(h, 0.62, 0.15 * sat)
        bold = kind in ("dir", "sum")
    else:
        fg = _rgb(h, 0.40, 0.25 * sat)
    if state == SELECTED and role != FILL:
        fg = Color.from_rgb(255, 215, 0)
        bold = True
    return Style(color=fg, bgcolor=_rgb(h, bg_l, bg_s), bold=bold)


def type_color(index: int) -> Color:
    """A bright swatch color for file category `index` (legend and list)."""
    h, sat = hue_sat(index)
    return _rgb(h, 0.62, 0.65 * sat)


def _kind(n: Node) -> str:
    if n.other:
        return "other"
    return "dir" if n.is_dir else "file"


def _clean(text: str) -> str:
    return "".join(ch if ch.isprintable() else "?" for ch in text)


def fit(text: str, width: int) -> str:
    """Truncate text to at most `width` cells, ending in an ellipsis if cut."""
    if cell_len(text) <= width:
        return text
    if width <= 0:
        return ""
    out, used = [], 0
    for ch in text:
        cw = cell_len(ch)
        if used + cw > width - 1:
            break
        out.append(ch)
        used += cw
    return "".join(out) + "…"


class Treemap(Widget, can_focus=True):
    DEFAULT_CSS = "Treemap { width: 1fr; height: 1fr; }"

    class HoverChanged(Message):
        def __init__(self, node: Node | None):
            super().__init__()
            self.node = node

    class SelectionChanged(Message):
        def __init__(self, node: Node | None):
            super().__init__()
            self.node = node

    class ZoomRequested(Message):
        def __init__(self, node: Node):
            super().__init__()
            self.node = node

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.view: Node | None = None
        self.hover: Node | None = None
        self.selected: Node | None = None
        self.max_depth = DEFAULT_DEPTH
        self.color_mode = "depth"  # or "type"
        self.summarize_types = True  # color collapsed boxes by their main type
        self._type_cache: dict[int, tuple[Node, list[int]]] = {}
        self._w = self._h = 0
        self._chars: list[list[str]] = []
        self._keys: list[list[tuple | None]] = []
        self._owner: list[list[Node | None]] = []
        self._rects: dict[int, tuple[Node, tuple[int, int, int, int]]] = {}

    # ---- public API -------------------------------------------------------

    def show(self, node: Node) -> None:
        self.view = node
        self.hover = None
        self.selected = None
        self.relayout()

    def select(self, node: Node | None) -> None:
        if node is not self.selected:
            self.selected = node
            self.refresh()
            self.post_message(self.SelectionChanged(node))

    def node_at(self, x: int, y: int) -> Node | None:
        if 0 <= y < self._h and 0 <= x < self._w:
            return self._owner[y][x]
        return None

    def as_text(self) -> str:
        """The map as plain text (for tests and debugging)."""
        return "\n".join("".join(row) for row in self._chars)

    def relayout(self) -> None:
        w, h = self.size.width, self.size.height
        self._w, self._h = w, h
        self._chars = [[" "] * w for _ in range(h)]
        self._keys = [[None] * w for _ in range(h)]
        self._owner = [[None] * w for _ in range(h)]
        self._rects = {}
        if self.view is not None and w > 0 and h > 0:
            self._draw(self.view, 0, 0, w, h, 0)
        self.refresh()

    # ---- layout -----------------------------------------------------------

    def _put(self, x: int, y: int, ch: str, key: tuple, owner: Node) -> None:
        self._chars[y][x] = ch
        self._keys[y][x] = key
        self._owner[y][x] = owner

    def _text(self, x: int, y: int, text: str, width: int, key: tuple, owner: Node) -> None:
        used = 0
        for ch in fit(text, width):
            cw = cell_len(ch)
            if cw == 0:
                continue
            self._put(x + used, y, ch, key, owner)
            if cw == 2:
                self._put(x + used + 1, y, "", key, owner)
            used += cw

    def _label(self, node: Node, width: int) -> str:
        """The best label that fits in `width` cells, or "" if none is readable."""
        size = fmt_size(node.size)
        if node.other:
            n = f"{node.other:,}"
            candidates = [f" +{n} small {size} ", f" +{n} small ", f" +{n} "]
        else:
            name = _clean(node.name)
            if node.parent is None and node.remote is not None:
                name = _clean(node.remote.label(node.name))
            elif node.is_dir and node.parent is not None:
                name += "/"
            candidates = [f" {name} {size} ", f" {name} "]
            if width - 2 >= MIN_NAME + 1:
                candidates.append(f" {fit(name, width - 2)} ")
        for text in candidates:
            if cell_len(text) <= width:
                return text
        return ""

    def clear_type_cache(self) -> None:
        """Forget per-folder type totals; call when the tree changes."""
        self._type_cache.clear()

    def type_sums(self, node: Node) -> list[int]:
        """Bytes per file category under `node` (cached for folders)."""
        if node.other:  # a "+N small" block: its items are kept in .children
            acc = [0] * (OTHER + 1)
            for c in node.children:
                for i, v in enumerate(self.type_sums(c)):
                    acc[i] += v
            return acc
        if not node.is_dir:
            sums = [0] * (OTHER + 1)
            sums[category_of(node.name)] = node.size
            return sums
        hit = self._type_cache.get(id(node))
        if hit is not None and hit[0] is node:
            return hit[1]
        sums = totals(node)
        self._type_cache[id(node)] = (node, sums)
        return sums

    def _hue_sat(self, node: Node, depth: int, collapsed: bool) -> tuple[float, float]:
        if self.color_mode != "type":
            return HUES[depth % len(HUES)], 1.0
        if not node.is_dir and not node.other:
            return hue_sat(category_of(node.name))
        if collapsed and self.summarize_types:
            sums = self.type_sums(node)
            main = max(range(len(sums)), key=sums.__getitem__)
            if sums[main] and main != OTHER:
                h, sat = hue_sat(main)
                return h, 0.7 * sat
        return 0.0, 0.0  # gray folders let the file colors stand out

    def _draw(self, node: Node, x0: int, y0: int, x1: int, y1: int, depth: int) -> None:
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return
        self._rects[id(node)] = (node, (x0, y0, x1, y1))
        kind = _kind(node)
        # Collapsed: drawn without its contents, so it stands for all of them.
        collapsed = bool(node.other) or (node.is_dir and (
            w < 3 or h < 3 or bool(self.max_depth and depth >= self.max_depth)))
        hs = self._hue_sat(node, depth, collapsed)
        style_kind = kind
        if self.color_mode == "type" and kind != "file" and hs[1] > 0:
            style_kind = "sum"

        if w < 3 or h < 2:  # too small for a frame: a shaded patch
            tiny = "file" if self.color_mode == "type" and hs[1] > 0 else "other"
            key = (*hs, tiny, FILL)
            for y in range(y0, y1):
                for x in range(x0, x1):
                    self._put(x, y, "░", key, node)
            return

        b = (*hs, style_kind, BORDER)
        f = (*hs, style_kind, FILL)
        self._put(x0, y0, "╭", b, node)
        self._put(x1 - 1, y0, "╮", b, node)
        self._put(x0, y1 - 1, "╰", b, node)
        self._put(x1 - 1, y1 - 1, "╯", b, node)
        for x in range(x0 + 1, x1 - 1):
            self._put(x, y0, "─", b, node)
            self._put(x, y1 - 1, "─", b, node)
        for y in range(y0 + 1, y1 - 1):
            self._put(x0, y, "│", b, node)
            self._put(x1 - 1, y, "│", b, node)
        self._text(x0 + 1, y0, self._label(node, w - 2), w - 2, (*hs, style_kind, LABEL), node)

        ix0, iy0, ix1, iy1 = x0 + 1, y0 + 1, x1 - 1, y1 - 1
        fill_ch = "░" if kind == "other" else " "
        for y in range(iy0, iy1):
            for x in range(ix0, ix1):
                self._put(x, y, fill_ch, f, node)
        if not node.is_dir or ix1 <= ix0 or iy1 <= iy0:
            return
        if self.max_depth and depth >= self.max_depth:
            # Depth limit reached: summarize the hidden contents instead.
            if node.count:
                note = f"{node.count:,} items"
                if cell_len(note) <= ix1 - ix0:
                    self._text(ix0, iy0, note, ix1 - ix0, f, node)
            return
        self._draw_children(node, ix0, iy0, ix1, iy1, depth + 1)

    def _draw_children(self, node: Node, x0: int, y0: int, x1: int, y1: int, depth: int) -> None:
        kids = [c for c in list(node.children) if c.size > 0]
        if not kids:
            return
        kids.sort(key=lambda c: c.size, reverse=True)
        total = sum(c.size for c in kids)
        scale = (x1 - x0) * (y1 - y0) / total
        shown: list[Node] = []
        rest: list[Node] = []
        for c in kids:
            if len(shown) < MAX_CHILDREN and c.size * scale >= MIN_AREA:
                shown.append(c)
            else:
                rest.append(c)
        rest_size = sum(c.size for c in rest)
        if len(rest) == 1 and rest_size * scale >= 1:
            shown.append(rest[0])
        elif rest:
            other = Node("", False, node)  # not added to node.children
            other.size, other.other = rest_size, len(rest)
            other.children = rest  # only for summing their file types
            shown.append(other)
            shown.sort(key=lambda c: c.size, reverse=True)

        rects = squarify([c.size for c in shown], x0, y0 * CELL_ASPECT,
                         x1 - x0, (y1 - y0) * CELL_ASPECT)
        for c, (rx, ry, rw, rh) in zip(shown, rects):
            cx0 = min(max(round(rx), x0), x1)
            cx1 = min(max(round(rx + rw), x0), x1)
            cy0 = min(max(round(ry / CELL_ASPECT), y0), y1)
            cy1 = min(max(round((ry + rh) / CELL_ASPECT), y0), y1)
            self._draw(c, cx0, cy0, cx1, cy1, depth)

    # ---- rendering --------------------------------------------------------

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        if y >= self._h or width != self._w:
            return Strip.blank(width)
        chars, keys, owners = self._chars[y], self._keys[y], self._owner[y]
        hover, sel = self.hover, self.selected
        segments: list[Segment] = []
        run: list[str] = []
        current = None
        for x in range(width):
            o = owners[x]
            state = NORMAL
            if o is not None:
                if o is sel:
                    state = SELECTED
                elif o is hover:
                    state = HOVER
            k = (keys[x], state)
            if k != current:
                if run:
                    segments.append(Segment("".join(run), style_for(*current)))
                run = []
                current = k
            run.append(chars[x])
        if run:
            segments.append(Segment("".join(run), style_for(*current)))
        return Strip(segments, width)

    # ---- events -----------------------------------------------------------

    def on_resize(self, event: events.Resize) -> None:
        self.relayout()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        node = self.node_at(event.x, event.y)
        if node is not self.hover:
            self.hover = node
            self.refresh()
            self.post_message(self.HoverChanged(node))

    def on_leave(self, event: events.Leave) -> None:
        if self.hover is not None:
            self.hover = None
            self.refresh()
            self.post_message(self.HoverChanged(None))

    def on_click(self, event: events.Click) -> None:
        node = self.node_at(event.x, event.y)
        if node is None:
            return
        if getattr(event, "chain", 1) >= 2:
            self.post_message(self.ZoomRequested(node))
        else:
            self.select(node)

    def move_selection(self, dx: int, dy: int) -> None:
        """Select the neighboring box in direction (dx, dy)."""
        cur = self.selected or self.hover
        entry = self._rects.get(id(cur)) if cur else None
        if entry is None:
            # Start from the first box under the view's frame.
            self.select(self.node_at(1, 1) or self.view)
            return
        _, (x0, y0, x1, y1) = entry
        cx, cy = (x0 + x1 - 1) // 2, (y0 + y1 - 1) // 2
        x, y = {(1, 0): (x1, cy), (-1, 0): (x0 - 1, cy),
                (0, 1): (cx, y1), (0, -1): (cx, y0 - 1)}[(dx, dy)]
        while 0 <= x < self._w and 0 <= y < self._h:
            o = self._owner[y][x]
            if o is not None and not cur.is_within(o):
                self.select(o)
                return
            x += dx
            y += dy
