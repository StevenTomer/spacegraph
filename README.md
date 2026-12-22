# spacegraph

A disk-usage treemap for the terminal, in the spirit of SpaceMonger. Every
folder is a box sized by how much disk space it takes up, with its contents
nested inside, so the space hogs stand out at a glance.

Runs on Linux, macOS and Windows: anywhere Python and a modern terminal do.

![spacegraph showing /usr/share](https://raw.githubusercontent.com/StevenTomer/spacegraph/main/docs/screenshot.png)

## Install

With [pipx](https://pipx.pypa.io/) (recommended for command-line tools):

    pipx install git+https://github.com/StevenTomer/spacegraph

Or with pip:

    pip install git+https://github.com/StevenTomer/spacegraph

Requires Python 3.10 or newer.

## Use

    spacegraph            # the current folder
    spacegraph ~/Downloads
    spacegraph -d 6 /     # draw six levels deep
    spacegraph -x /       # also cross into other mounted filesystems

The map fills in while the scan runs.

| Key | Action |
|---|---|
| mouse | hover shows path and size; click selects; double-click zooms in |
| arrows | move the selection between boxes |
| Enter / Backspace | zoom in / out |
| `+` / `-` | draw more / fewer levels (past 12 means all) |
| `o` | open with the system's default app |
| `d` | move to the trash (asks first) |
| `r` | rescan the current view |
| `q` | quit |

Shaded `+N small` blocks gather up items too small to draw on their own.

## Notes

- Sizes are space used on disk, like `du`, so sparse files count for what
  they really occupy. On Windows, where that isn't available, file sizes are
  used instead.
- Symbolic links and Windows junctions are not followed, and hard-linked
  files are counted once (except on Windows).
- By default the scan stays on one filesystem, so scanning `/` skips other
  mounts; press `r` on a mount's box to scan it.

## Development

    git clone https://github.com/StevenTomer/spacegraph
    cd spacegraph
    python -m venv .venv
    .venv/bin/pip install -e ".[dev]"
    .venv/bin/pytest

## License

MIT
