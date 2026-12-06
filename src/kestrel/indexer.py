"""The "Go to" indexer, run in a separate process so it never slows down the UI.

Usage: python indexer.py OUTPUT LIMIT ROOT [ROOT…]
Writes OUTPUT.dirs and OUTPUT.files (one path per line), then prints "done N" on stdout.
Progress ("n N") is written to stderr.
"""
import os
import sys
import time

SKIP = {".cache", "node_modules", ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", ".tox",
        ".mypy_cache", ".npm", ".cargo", ".rustup", "proc", "sys", "dev", "run", "snap", ".steam",
        ".var", ".gradle", ".m2", "Trash"}


def main():
    """Walk the roots (at low priority), then atomically write the dirs and files lists."""
    out, limit, roots = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    try:
        os.nice(10)
    except OSError:
        pass
    dirs, files = [], []
    stack = list(roots)
    seen = set()
    last = time.monotonic()
    while stack and len(dirs) + len(files) < limit:
        d = stack.pop()
        try:
            real = os.path.realpath(d)
            if real in seen:
                continue
            seen.add(real)
            with os.scandir(d) as it:
                for e in it:
                    if "\n" in e.name:
                        continue
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        is_dir = False
                    if is_dir:
                        dirs.append(e.path)
                        if e.name not in SKIP:
                            stack.append(e.path)
                    else:
                        files.append(e.path)
        except OSError:
            continue
        now = time.monotonic()
        if now - last > 0.3:
            last = now
            sys.stderr.write(f"n {len(dirs) + len(files)}\n")
            sys.stderr.flush()
    for suffix, items in ((".dirs", dirs), (".files", files)):
        tmp = out + suffix + ".part"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write("\n".join(items))
        os.replace(tmp, out + suffix)
    sys.stdout.write(f"done {len(dirs) + len(files)}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
