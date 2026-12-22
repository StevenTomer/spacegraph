"""Squarified treemap layout (Bruls, Huizing & van Wijk, 2000)."""
from __future__ import annotations

INF = float("inf")

Rect = tuple[float, float, float, float]  # x, y, w, h


def _worst(total: float, smallest: float, largest: float, side: float) -> float:
    """Worst aspect ratio in a row of areas laid along a side of length `side`."""
    if smallest <= 0:
        return INF
    t2 = total * total
    s2 = side * side
    return max(s2 * largest / t2, t2 / (s2 * smallest))


def squarify(values: list[float], x: float, y: float, w: float, h: float) -> list[Rect]:
    """Lay out `values` (positive, ideally sorted largest first) inside a rectangle.

    Returns one (x, y, w, h) per value, in the same order. The rectangles tile
    the input rectangle exactly, with areas proportional to the values.
    """
    n = len(values)
    total = float(sum(values))
    if n == 0:
        return []
    if total <= 0 or w <= 0 or h <= 0:
        return [(x, y, 0.0, 0.0)] * n

    scale = w * h / total
    areas = [v * scale for v in values]
    rects: list[Rect] = []
    i = 0
    while i < n:
        side = min(w, h)
        if side <= 0:
            rects.extend([(x, y, 0.0, 0.0)] * (n - i))
            break
        # Grow the row while doing so does not make its worst aspect ratio worse.
        j, s, lo, hi, best = i, 0.0, INF, 0.0, INF
        while j < n:
            a = areas[j]
            s2, lo2, hi2 = s + a, min(lo, a), max(hi, a)
            ratio = _worst(s2, lo2, hi2, side)
            if j > i and ratio > best:
                break
            s, lo, hi, best = s2, lo2, hi2, ratio
            j += 1
        row = areas[i:j]
        if w >= h:  # a column down the left edge
            thick = s / h
            yy = y
            for a in row:
                rh = a / thick
                rects.append((x, yy, thick, rh))
                yy += rh
            x += thick
            w -= thick
        else:  # a row along the top edge
            thick = s / w
            xx = x
            for a in row:
                rw = a / thick
                rects.append((xx, y, rw, thick))
                xx += rw
            y += thick
            h -= thick
        i = j
    return rects
