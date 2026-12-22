"""File categories by extension, for coloring by file type."""
from __future__ import annotations

import os
from typing import NamedTuple

from .scan import Node


class Category(NamedTuple):
    name: str
    hue: float
    sat: float   # 0 for gray
    exts: str


CATEGORIES = [
    Category("video", 0.00, 1.0,
             "mp4 mkv avi mov webm wmv flv m4v mpg mpeg m2ts mts vob 3gp ogv"),
    Category("audio", 0.83, 1.0,
             "mp3 flac wav ogg oga opus m4a aac wma aiff aif mid midi ape wv sf2 sf3 sfz midnam"),
    Category("image", 0.15, 1.0,
             "jpg jpeg png gif bmp tif tiff webp heic heif avif raw cr2 cr3 nef arw dng "
             "svg svgz psd xcf kra ico icns exr hdr pgm ppm pbm pnm xpm xbm"),
    Category("archive", 0.07, 1.0,
             "zip tar gz tgz bz2 tbz2 xz txz zst lz lz4 lzma 7z rar cab jar war whl egg "
             "deb rpm apk snap flatpak appimage msi pkg dmg iso img qcow2 vmdk vdi vhd vhdx ova"),
    Category("document", 0.58, 1.0,
             "pdf doc docx odt rtf txt md rst tex epub mobi djvu xls xlsx ods csv tsv "
             "ppt pptx odp pages numbers key ps eps ly mscz chm qch page docbook info"),
    Category("code", 0.33, 1.0,
             "py pyi js mjs cjs ts tsx jsx c h cc cpp cxx hh hpp rs go java kt kts scala "
             "rb php pl pm sh bash zsh fish ps1 bat cmd lua swift m mm cs fs vb r jl dart "
             "html htm css scss sass less vue svelte json jsonc yaml yml toml ini cfg conf "
             "xml xsd xsl xslt sql cmake mk gradle ipynb el vim hs ml ex exs erl clj zig nim"),
    Category("program", 0.50, 1.0,
             "exe dll so dylib a lib o obj ko sys pyc pyo pyd class dex wasm elf bin out "
             "node beam rlib pdb"),
    Category("data", 0.72, 1.0,
             "db sqlite sqlite3 mdb accdb parquet feather arrow avro orc npy npz pkl pickle "
             "h5 hdf5 nc mat pt pth ckpt onnx safetensors gguf tflite pb mdl "
             "pack idx log journal dat cache mo qm po pot dic dict aff pak mmdb cube index"),
    Category("font", 0.93, 1.0,
             "ttf ttc otf woff woff2 pfb pfa afm pcf bdf fon"),
]
OTHER = len(CATEGORIES)
NAMES = [c.name for c in CATEGORIES] + ["other"]

_BY_EXT = {ext: i for i, c in enumerate(CATEGORIES) for ext in c.exts.split()}


def category_of(name: str) -> int:
    """Index into CATEGORIES for a file name, or OTHER."""
    ext = os.path.splitext(name)[1]
    if not ext:
        return OTHER
    return _BY_EXT.get(ext[1:].lower(), OTHER)


def hue_sat(index: int) -> tuple[float, float]:
    if index >= OTHER:
        return 0.0, 0.0
    c = CATEGORIES[index]
    return c.hue, c.sat


def totals(node: Node) -> list[int]:
    """Bytes per category in `node`'s subtree, indexed like NAMES."""
    sums = [0] * (OTHER + 1)
    get = _BY_EXT.get
    stack = [node]
    pop, extend = stack.pop, stack.extend
    while stack:
        n = pop()
        if n.is_dir:
            extend(n.children)
            continue
        name = n.name
        dot = name.rfind(".")
        # dot > 0: a leading dot (".bashrc") is not an extension, as in splitext
        sums[get(name[dot + 1:].lower(), OTHER) if dot > 0 else OTHER] += n.size
    return sums
