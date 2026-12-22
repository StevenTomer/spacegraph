import random

import pytest

from spacegraph.squarify import squarify


@pytest.mark.parametrize("seed", range(20))
def test_tiles_rectangle(seed):
    rng = random.Random(seed)
    vals = sorted((rng.uniform(1, 1000) for _ in range(rng.randint(1, 60))), reverse=True)
    W, H = rng.uniform(5, 200), rng.uniform(5, 100)
    rects = squarify(vals, 10, 20, W, H)
    assert len(rects) == len(vals)
    total = sum(vals)
    for v, (x, y, w, h) in zip(vals, rects):
        assert w * h == pytest.approx(v / total * W * H, rel=1e-6)
        assert x >= 10 - 1e-6 and y >= 20 - 1e-6
        assert x + w <= 10 + W + 1e-6 and y + h <= 20 + H + 1e-6


def test_squarish():
    rects = squarify([1] * 16, 0, 0, 100, 100)
    for _, _, w, h in rects:
        assert max(w / h, h / w) < 1.5


def test_degenerate():
    assert squarify([], 0, 0, 10, 10) == []
    assert squarify([0, 0], 0, 0, 10, 10) == [(0, 0, 0.0, 0.0)] * 2
