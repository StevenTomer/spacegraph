from spacegraph.filetypes import CATEGORIES, NAMES, OTHER, category_of, totals
from spacegraph.scan import Node


def cat(name):
    return NAMES[category_of(name)]


def test_categories():
    assert cat("movie.MKV") == "video"
    assert cat("song.flac") == "audio"
    assert cat("photo.JPeG") == "image"
    assert cat("backup.tar.gz") == "archive"
    assert cat("paper.pdf") == "document"
    assert cat("main.py") == "code"
    assert cat("libfoo.so") == "program"
    assert cat("model.safetensors") == "data"
    assert cat("DejaVuSans.ttf") == "font"
    assert cat("Makefile") == "other"
    assert cat(".bashrc") == "other"  # a leading dot is not an extension
    assert cat("weird.") == "other"


def test_no_extension_in_two_categories():
    seen = {}
    for c in CATEGORIES:
        for ext in c.exts.split():
            assert ext not in seen, f"{ext} in {seen.get(ext)} and {c.name}"
            seen[ext] = c.name


def test_totals():
    root = Node("/", True)
    sub = Node("sub", True, root)
    root.children.append(sub)
    for name, size, parent in [("a.mp4", 100, root), ("b.mp4", 50, sub), ("c.txt", 7, sub),
                               ("README", 3, root)]:
        n = Node(name, False, parent)
        n.size = size
        parent.children.append(n)
    sums = totals(root)
    assert sums[NAMES.index("video")] == 150
    assert sums[NAMES.index("document")] == 7
    assert sums[OTHER] == 3
