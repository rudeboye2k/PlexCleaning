#!/usr/bin/env python3
"""Report what is actually eating your disk, biggest first.

Two ways to find out, and they answer different questions:

  Ask Sonarr/Radarr   instant, because they already track size on disk, and you
                      get episode counts, GB per episode, airing status and
                      monitored state along with it.

  Walk the disk       slow, but it is the only thing that sees what the *arrs
                      do not: orphaned files, old downloads, stray extras,
                      duplicate folders, everything nobody is tracking.

Do both and the difference between them is, itself, the answer.

    # Instant: biggest shows and movies, straight from the *arrs
    ./spacereport.py --sonarr http://10.12.128.4:8989 --sonarr-key KEY \\
                     --radarr http://10.12.128.4:7878 --radarr-key KEY

    # Which seasons of the worst offenders are the problem
    ./spacereport.py --sonarr ... --sonarr-key KEY --seasons --top 15

    # What is on disk that Sonarr and Radarr know nothing about
    ./spacereport.py --scan /mnt/video --scan /mnt/video2 \\
                     --sonarr ... --sonarr-key KEY --radarr ... --radarr-key KEY \\
                     --orphans

    # Keep your favourites out of it
    ./spacereport.py --sonarr ... --sonarr-key KEY --exclude-file ~/favourites.txt

Output is a table by default; --format csv or json to pipe it somewhere.

Reads only. Nothing here deletes, moves or modifies anything.

A note on where to run the disk walk: over a CIFS/NFS mount every directory is
a round trip, so walking a large share from another machine can take hours.
If you can, run it on the box that owns the disks, against the local path.
"""
from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

VIDEO_SUFFIXES = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".mov", ".wmv", ".m2ts", ".iso"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def human(num_bytes: float) -> str:
    for unit, size in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if abs(num_bytes) >= size:
            return f"{num_bytes / size:,.1f} {unit}"
    return f"{num_bytes:.0f} B"


def api(base: str, key: str, path: str, service: str) -> Any:
    url = f"{base.rstrip('/')}/api/v3/{path.lstrip('/')}"
    req = urllib.request.Request(url, headers={"X-Api-Key": key, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"{service} returned HTTP {exc.code} for /{path}. Check the API key.")
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not reach {service} at {base}: {exc.reason}")


@dataclass
class Entry:
    title: str
    size: int
    kind: str                      # series | movie | folder
    path: str = ""
    items: int = 0                 # episodes / files
    status: str = ""
    monitored: bool = True
    source: str = ""
    seasons: list[tuple[str, int, int]] = field(default_factory=list)

    @property
    def per_item(self) -> float:
        return self.size / self.items if self.items else 0.0


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def from_sonarr(base: str, key: str, want_seasons: bool) -> list[Entry]:
    out = []
    for series in api(base, key, "series", "Sonarr"):
        stats = series.get("statistics") or {}
        size = int(stats.get("sizeOnDisk") or 0)
        if not size:
            continue
        entry = Entry(
            title=series.get("title", "?"),
            size=size,
            kind="series",
            path=series.get("path", ""),
            items=int(stats.get("episodeFileCount") or 0),
            status=str(series.get("status") or ""),
            monitored=bool(series.get("monitored")),
            source="sonarr",
        )
        if want_seasons:
            for season in series.get("seasons", []) or []:
                sstats = season.get("statistics") or {}
                ssize = int(sstats.get("sizeOnDisk") or 0)
                if ssize:
                    entry.seasons.append((f"Season {season.get('seasonNumber', '?')}",
                                          ssize, int(sstats.get("episodeFileCount") or 0)))
            entry.seasons.sort(key=lambda s: -s[1])
        out.append(entry)
    return out


def from_radarr(base: str, key: str) -> list[Entry]:
    out = []
    for movie in api(base, key, "movie", "Radarr"):
        size = int(movie.get("sizeOnDisk") or 0)
        if not size:
            continue
        quality = ((movie.get("movieFile") or {}).get("quality") or {}).get("quality") or {}
        out.append(Entry(
            title=f"{movie.get('title', '?')} ({movie.get('year', '')})".replace(" ()", ""),
            size=size,
            kind="movie",
            path=movie.get("path", ""),
            items=1 if movie.get("hasFile") else 0,
            status=str(quality.get("name") or ""),
            monitored=bool(movie.get("monitored")),
            source="radarr",
        ))
    return out


def walk(roots: list[Path], depth: int, verbose: bool) -> list[Entry]:
    """Total each directory `depth` levels below each root.

    Depth 1 over /mnt/video gives one row per show or movie folder, which is
    the level people actually think in.
    """
    out: list[Entry] = []
    for root in roots:
        if not root.exists():
            print(f"  ! not found, skipping: {root}", file=sys.stderr)
            continue
        started = time.time()
        if verbose:
            print(f"  walking {root} ...", file=sys.stderr, flush=True)
        for target in _targets(root, depth):
            size, count = _tree_size(target)
            if size:
                out.append(Entry(title=target.name, size=size, kind="folder",
                                 path=str(target), items=count, source=str(root)))
        if verbose:
            print(f"    {time.time() - started:,.0f}s", file=sys.stderr, flush=True)
    return out


def _targets(root: Path, depth: int) -> Iterable[Path]:
    if depth <= 0:
        yield root
        return
    try:
        children = [e for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
    except OSError as exc:
        print(f"  ! {root}: {exc}", file=sys.stderr)
        return
    for child in children:
        yield from _targets(Path(child.path), depth - 1)


def _tree_size(path: Path) -> tuple[int, int]:
    total = files = 0
    stack = [str(path)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, files


# ---------------------------------------------------------------------------
# Filters and output
# ---------------------------------------------------------------------------

def load_excludes(args) -> list[str]:
    patterns = list(args.exclude)
    if args.exclude_file:
        try:
            for line in Path(args.exclude_file).expanduser().read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    patterns.append(line)
        except OSError as exc:
            raise SystemExit(f"Could not read --exclude-file: {exc}")
    return [p.lower() for p in patterns]


def excluded(entry: Entry, patterns: list[str]) -> bool:
    name = entry.title.lower()
    for pattern in patterns:
        # A bare word matches anywhere; anything with a glob character is a glob.
        if any(ch in pattern for ch in "*?["):
            if fnmatch.fnmatch(name, pattern):
                return True
        elif pattern in name:
            return True
    return False


def find_orphans(folders: list[Entry], known: list[Entry]) -> list[Entry]:
    """Scanned folders that no *arr claims.

    Matched on path first, since that is exact, then on folder name, which
    catches a library the *arr knows under a slightly different root.
    """
    known_paths = {Path(e.path).resolve() for e in known if e.path}
    known_names = {Path(e.path).name.lower() for e in known if e.path}
    known_names |= {e.title.lower() for e in known}

    orphans = []
    for folder in folders:
        here = Path(folder.path)
        try:
            resolved = here.resolve()
        except OSError:
            resolved = here
        if resolved in known_paths or here.name.lower() in known_names:
            continue
        orphans.append(folder)
    return orphans


def table(entries: list[Entry], title: str, args, *, show_per_item: bool = True) -> None:
    if not entries:
        print(f"\n{title}: nothing to report.")
        return
    total = sum(e.size for e in entries)
    shown = entries[:args.top] if args.top else entries

    print(f"\n{title}")
    print(f"  {len(entries)} item(s), {human(total)} total"
          f"{f' — showing the {len(shown)} largest' if len(shown) < len(entries) else ''}")
    print()
    head = f"  {'SIZE':>10}  {'ITEMS':>6}"
    if show_per_item:
        head += f"  {'EACH':>9}"
    head += f"  {'STATUS':<12}  TITLE"
    print(head)
    print(f"  {'-' * 10}  {'-' * 6}" + (f"  {'-' * 9}" if show_per_item else "") +
          f"  {'-' * 12}  {'-' * 44}")

    for entry in shown:
        row = f"  {human(entry.size):>10}  {entry.items:>6}"
        if show_per_item:
            row += f"  {human(entry.per_item) if entry.items else '—':>9}"
        flag = entry.status[:12]
        if not entry.monitored:
            flag = (flag + " ·unmon")[:12]
        row += f"  {flag:<12}  {entry.title[:44]}"
        print(row)

        for name, ssize, scount in entry.seasons[:args.season_limit]:
            print(f"  {human(ssize):>10}  {scount:>6}"
                  + (f"  {human(ssize / scount) if scount else '—':>9}" if show_per_item else "")
                  + f"  {'':<12}    └ {name}")


def emit_csv(entries: list[Entry]) -> None:
    writer = csv.writer(sys.stdout)
    writer.writerow(["title", "kind", "source", "bytes", "gb", "items",
                     "bytes_per_item", "status", "monitored", "path"])
    for e in entries:
        writer.writerow([e.title, e.kind, e.source, e.size, round(e.size / 1e9, 2),
                         e.items, int(e.per_item), e.status, int(e.monitored), e.path])


def emit_json(entries: list[Entry]) -> None:
    json.dump([{
        "title": e.title, "kind": e.kind, "source": e.source, "bytes": e.size,
        "gb": round(e.size / 1e9, 2), "items": e.items,
        "bytes_per_item": int(e.per_item), "status": e.status,
        "monitored": e.monitored, "path": e.path,
        "seasons": [{"name": n, "bytes": b, "episodes": c} for n, b, c in e.seasons],
    } for e in entries], sys.stdout, indent=2)
    print()


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)

    src = p.add_argument_group("where to look")
    src.add_argument("--sonarr", metavar="URL")
    src.add_argument("--sonarr-key", default=os.environ.get("SONARR_API_KEY", ""))
    src.add_argument("--radarr", metavar="URL")
    src.add_argument("--radarr-key", default=os.environ.get("RADARR_API_KEY", ""))
    src.add_argument("--scan", action="append", default=[], metavar="DIR",
                     help="walk this directory too; repeatable (slow over a network mount)")
    src.add_argument("--depth", type=int, default=1,
                     help="how many levels below each --scan root to total (default: 1)")

    out = p.add_argument_group("what to show")
    out.add_argument("--top", type=int, default=25, help="rows per section, 0 for all (default: 25)")
    out.add_argument("--min-gb", type=float, default=0, help="ignore anything smaller")
    out.add_argument("--seasons", action="store_true",
                     help="break the biggest shows down by season")
    out.add_argument("--season-limit", type=int, default=5,
                     help="seasons to list per show (default: 5)")
    out.add_argument("--orphans", action="store_true",
                     help="list scanned folders that no *arr claims (needs --scan and an *arr)")
    out.add_argument("--unwatched-first", action="store_true",
                     help="sort by GB per episode instead of total — finds bloated encodes")
    out.add_argument("--format", choices=["table", "csv", "json"], default="table")
    out.add_argument("--quiet", action="store_true", help="no progress on stderr")

    keep = p.add_argument_group("things to leave alone")
    keep.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                      help="skip titles containing this (or a glob); repeatable")
    keep.add_argument("--exclude-file", metavar="FILE",
                      help="file of titles to skip, one per line, # for comments")

    args = p.parse_args(argv)

    if not (args.sonarr or args.radarr or args.scan):
        print("Nothing to look at. Pass --sonarr, --radarr and/or --scan.", file=sys.stderr)
        return 2
    if args.sonarr and not args.sonarr_key:
        print("--sonarr needs --sonarr-key (or SONARR_API_KEY).", file=sys.stderr)
        return 2
    if args.radarr and not args.radarr_key:
        print("--radarr needs --radarr-key (or RADARR_API_KEY).", file=sys.stderr)
        return 2

    verbose = not args.quiet and args.format == "table"
    patterns = load_excludes(args)

    series = from_sonarr(args.sonarr, args.sonarr_key, args.seasons) if args.sonarr else []
    movies = from_radarr(args.radarr, args.radarr_key) if args.radarr else []
    folders = walk([Path(s).expanduser() for s in args.scan], args.depth, verbose) if args.scan else []

    # Keep a record of what was held back, so the numbers still add up for you.
    skipped = [e for e in series + movies + folders if excluded(e, patterns)]
    series = [e for e in series if not excluded(e, patterns)]
    movies = [e for e in movies if not excluded(e, patterns)]
    folders = [e for e in folders if not excluded(e, patterns)]

    floor = args.min_gb * 1e9
    if floor:
        series = [e for e in series if e.size >= floor]
        movies = [e for e in movies if e.size >= floor]
        folders = [e for e in folders if e.size >= floor]

    key = (lambda e: -e.per_item) if args.unwatched_first else (lambda e: -e.size)
    for group in (series, movies, folders):
        group.sort(key=key)

    if args.format != "table":
        everything = series + movies + folders
        everything.sort(key=key)
        (emit_csv if args.format == "csv" else emit_json)(everything)
        return 0

    grand = sum(e.size for e in series + movies + folders)
    print(f"\nSpace report — {human(grand)} across "
          f"{len(series) + len(movies) + len(folders)} item(s)"
          + (", sorted by size per episode" if args.unwatched_first else ""))
    if skipped:
        print(f"  Left alone: {len(skipped)} excluded title(s), "
              f"{human(sum(e.size for e in skipped))}")

    if series:
        table(series, "TV shows (Sonarr)", args)
    if movies:
        table(movies, "Movies (Radarr)", args, show_per_item=False)
    if folders and not args.orphans:
        table(folders, f"On disk (depth {args.depth})", args)

    if args.orphans:
        if not folders:
            print("\nOrphans: nothing scanned. Add --scan DIR.")
        elif not (series or movies):
            print("\nOrphans: nothing to compare against. Add --sonarr and/or --radarr.")
        else:
            orphans = find_orphans(folders, series + movies)
            table(orphans, "Orphans — on disk, unknown to Sonarr/Radarr", args)
            if orphans:
                print("\n  These are the ones worth eyeballing by hand: old downloads,")
                print("  renamed folders, leftovers from a library you moved. Check a few")
                print("  before deleting anything — a path mismatch looks the same as junk.")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
