# Scripts

Standalone helpers for reclaiming space. Neither is part of the container, and
neither needs PlexCleaner installed — they are plain Python 3 with no
dependencies beyond `ffmpeg`/`ffprobe` (for `reencode.py`).

Both **default to a dry run.** `--apply` is required before anything is written.

Run them on whichever machine does the work — for re-encoding that means the box
with the fast CPU or a QuickSync/NVENC GPU, not the NAS.

---

## `spacereport.py` — where did the space actually go?

Start here. Read-only; it deletes nothing.

```bash
# Instant — the *arrs already know every size, no disk walk needed
./spacereport.py --sonarr http://10.12.128.4:8989 --sonarr-key KEY \
                 --radarr http://10.12.128.4:7878 --radarr-key KEY

# Which seasons of the worst offenders are the problem
./spacereport.py --sonarr ... --sonarr-key KEY --seasons --top 15

# Bloated encodes rather than long shows: sorts by GB per episode
./spacereport.py --sonarr ... --sonarr-key KEY --unwatched-first

# What is on disk that nothing is tracking
./spacereport.py --scan /mnt/video --scan /mnt/video2 --depth 2 \
                 --sonarr ... --sonarr-key KEY --radarr ... --radarr-key KEY --orphans

# Keep your favourites out of the report entirely
./spacereport.py --sonarr ... --sonarr-key KEY --exclude-file ~/favourites.txt

# Pipe it somewhere
./spacereport.py --sonarr ... --sonarr-key KEY --format csv > space.csv
```

Two sources, answering different questions:

- **The \*arrs** are instant, because they already track size on disk, and they
  carry episode counts, airing status and monitored state with it.
- **A disk walk** (`--scan`) is slow but sees what the \*arrs cannot: orphaned
  files, old downloads, stray extras, folders from a library you moved.

`--orphans` is the difference between the two, and it is usually where the
surprises are.

**Sorting by `--unwatched-first`** ranks by GB *per episode* instead of total.
A 300-episode reality show at 3 GB each is a big number but a sane encode; a
62-episode series at 30 GB each is a remux you could halve.

**Favourites:** one title per line in a file, `#` for comments, globs allowed.
Excluded titles are skipped but still counted, so the report tells you
`Left alone: 3 excluded title(s), 2.5 TB` rather than quietly changing the maths.

**Where to run the disk walk:** over CIFS/NFS every directory is a round trip,
so walking a large share from another machine can take hours. Run it on the box
that owns the disks, against the local path, if you can.

---

## Which one do I want?

Once `spacereport.py` has told you where the space went, these two act on it.

|  | `reencode.py` | `regrab.py` |
|---|---|---|
| Costs | CPU/GPU time | Bandwidth |
| Savings | Predictable — you pick the quality | Depends on a smaller release existing |
| Quality | Slight generation loss | Fresh encode from source |
| Risk | Can lose Dolby Vision; irreversible | Low — the \*arr manages it |
| Best when | You have hardware encode, or lots of remuxes | You have bandwidth and good indexers |

If you have an iGPU with QuickSync (`ls /dev/dri` shows `renderD128`), or lots of
cores, re-encoding wins on a large library. Without hardware encode, a 4K film
can take 10+ hours on a NAS CPU — re-grab instead.

**A useful split:** `regrab.py` for titles where a good smaller release exists,
`reencode.py` for the remuxes nothing smaller exists for.

---

## `reencode.py` — transcode oversized files to HEVC

```bash
# What would it touch?
./reencode.py --source /mnt/video --min-gb 20

# Do it, for one night, keeping originals until you trust it
./reencode.py --source /mnt/video --min-gb 20 --apply \
    --scratch /var/tmp/reencode --until 06:00 --keep-originals
```

Nightly:

```cron
0 22 * * *  /opt/plexcleaner/scripts/reencode.py --source /mnt/video \
              --min-gb 20 --apply --scratch /var/tmp/reencode --until 06:00 \
              >> /var/log/reencode.log 2>&1
```

What makes it safe to leave running:

- Encodes to scratch, never in place, so a crash cannot truncate a film.
- Verifies before replacing — the output must probe cleanly, match the original's
  duration within a few seconds, keep every stream, and actually be smaller.
  Any failure and the original is untouched.
- Skips Dolby Vision (the layer does not survive), anything already HEVC/AV1,
  and files modified in the last hour (likely still downloading).
- Remembers what it did, so a nightly run resumes instead of restarting.
- Stops cleanly on Ctrl-C or `--until`, finishing the file in flight.

**Put `--scratch` on a disk with room.** The encode lands there first, so a full
share is not a problem — but a full scratch is.

Pick your quality on one film before committing: `--quality` is QSV
`global_quality` or x265 CRF, lower is better, 22–26 is the useful range.

---

## `regrab.py` — make Radarr/Sonarr fetch something smaller

```bash
# What is big?
./regrab.py --radarr http://10.12.128.4:7878 --api-key KEY --min-gb 20

# Which profiles exist?
./regrab.py --radarr http://10.12.128.4:7878 --api-key KEY --list-profiles

# Move the biggest one to a capped profile and search. Start with --max 1.
./regrab.py --radarr http://10.12.128.4:7878 --api-key KEY --min-gb 20 \
    --quality Remux --profile "HD-1080p" --search --max 1 --apply
```

**The part that trips people up:** Radarr does not delete a file for being large.
It replaces a file when it grabs something its profile ranks *higher*. Pointing a
90 GB 2160p remux at a profile topping out at 1080p is what makes the current
file unwanted. Changing the profile without `--search` does nothing; searching
without changing the profile finds nothing better.

**The size cap lives in the profile, not here.** Settings → Quality → Max MB/min.
Roughly 40 MB/min gives a 5 GB two-hour film. Set that first or you may re-grab
something just as large.

---

## Finding the candidates

PlexCleaner's Media page is the shortlist. Set **Min GB** and **Codec: Not HEVC**
and the footer tells you the prize before you start. `reencode.py` can read that
list directly with `--plexcleaner http://host:8585` (it still needs `--source` to
find the files on disk, since Plex does not expose paths).
