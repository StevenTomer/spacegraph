# spacegraph

[![PyPI](https://img.shields.io/pypi/v/spacegraph-cli)](https://pypi.org/project/spacegraph-cli/)

A disk-usage treemap for the terminal, in the spirit of SpaceMonger. Every
folder is a box sized by how much disk space it takes up, with its contents
nested inside, so the space hogs stand out at a glance.

Runs on Linux, macOS and Windows: anywhere Python and a modern terminal do.

![spacegraph showing /usr/share](https://raw.githubusercontent.com/StevenTomer/spacegraph/main/docs/screenshot.png)

## Install

With [pipx](https://pipx.pypa.io/) (recommended for command-line tools):

    pipx install spacegraph-cli

Or with pip:

    pip install spacegraph-cli

Either way the command is `spacegraph`. To install the latest code from
GitHub instead:

    pipx install git+https://github.com/StevenTomer/spacegraph

Requires Python 3.10 or newer.

## Use

    spacegraph            # the current folder
    spacegraph ~/Downloads
    spacegraph -d 6 /     # draw six levels deep
    spacegraph -x /       # also cross into other mounted filesystems
    spacegraph -l         # start with the sorted list panel open
    spacegraph -c type    # color by file type
    spacegraph me@server:~/work      # a folder on another machine, over ssh

The map fills in while the scan runs. The top bar shows how the current
folder compares with the whole disk it's on: a bar with this folder in
bright cyan, other used space in gray and free space shaded, then its share
of the disk and how much is free.

| Key | Action |
|---|---|
| mouse | hover shows path and size; click selects; double-click zooms in |
| arrows | move the selection between boxes |
| Enter / Backspace | zoom in / out |
| `+` / `-` | draw more / fewer levels (past 12 means all) |
| `l` | show or hide the list of the current folder's contents, largest first |
| `c` | color by folder depth or by file type |
| Tab | switch between the map and the list |
| `o` | open with the system's default app |
| `d` | move to the trash (asks first); on a remote folder, delete permanently |
| `r` | rescan the current view |
| `q` | quit |

Shaded `+N small` blocks gather up items too small to draw on their own;
the list panel shows everything, including what's in them. Moving through
the list selects in the map, and Enter on a folder zooms into it.

## Remote folders

Give a folder on another machine the way `scp` would, or as an ssh URL:

    spacegraph me@server:~/work
    spacegraph server:/var/log               # a host from ~/.ssh/config
    spacegraph ssh://me@server:2222/srv/data

spacegraph runs your own `ssh`, so keys, agents, `~/.ssh/config` and jump
hosts all work, and any password prompt appears before the map opens. The
remote machine needs `python3`; nothing gets installed there. A small
scanner is sent over the connection, and only the sizes come back, so even
large trees load quickly.

On Linux and macOS the connection stays open for ten minutes (an ssh
control socket in `~/.ssh`), so `r` rescans without logging in again.

There's no trash on the far side, so on a remote folder `d` deletes
permanently. You have to type the item's name to confirm. The remote
side also refuses anything outside the scanned folder, the scanned folder
itself, and anything that has changed between file and folder since the
scan. A symbolic link is removed as a link; what it points to is left alone.
If some of it can't be deleted (permissions, say), spacegraph tells you
and rescans that folder to show what's left. Opening files (`o`) only
works for local folders.

## Colors

By default each nesting level gets its own color. Press `c` to color by file
type instead: video, audio, image, archive, document, code, program, data,
font and other. Folders turn gray so the file colors stand out. A folder
drawn without its contents (at the depth limit, or too small to open up) and
each `+N small` block take the color of the type that fills most of them. A
legend under the map totals each type within the current view.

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
