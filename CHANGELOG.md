# Changelog

Notable changes per release. Versions follow [semantic versioning](https://semver.org):
the major number changes when an existing install needs you to do something.

The version lives in one place, `plexcleaner/__init__.py`; `pyproject.toml` reads
it from there. Tagging a release as `vX.Y.Z` makes CI publish matching image tags
alongside `latest`, so `ghcr.io/<owner>/plexcleaner:2.0.0` pins a known build.

## 2.1.0 — 2026-11-28

### Added

- **Choose which services a plan acts on.** An item usually lives in several
  places at once, and you do not always want all of them touched. The Media and
  Users pages now carry an *Act on* row — untick Sonarr to clear something from
  Plex and Seerr while leaving the download alone, or tick only Seerr to make a
  title requestable again without deleting anything.
- The plan records what it was limited to, and **says what the selection leaves
  behind** before you execute it. Excluding Sonarr while keeping Plex means Plex
  deletes the files and Sonarr keeps an entry pointing at nothing, which its
  import list may then re-download — so the plan says exactly that. Excluding
  Plex means the library shows the item until its next scan. Excluding Seerr
  means it still reads as available there.
- Leaving every service ticked behaves exactly as before, and a selection that
  matches nothing explains that it was the restriction rather than the rows.

## 2.0.1 — 2026-11-28

### Fixed

- **Revoking a Plex share actually works.** It called `delete()` on the share
  object, which plexapi has never had, so every user removal failed. It now
  goes through `updateFriend`, naming the libraries currently shared — passing
  an empty section list, as the fallback path did, resolves to no section ids
  and makes plexapi log a warning and do nothing, which would have reported a
  success that never happened.
- The revoke is confirmed against plex.tv afterwards rather than assumed. If
  the share is still there the step fails loudly; if plex.tv cannot be re-read,
  the result says the revoke could not be confirmed instead of claiming it
  worked. Confirming no longer drops the cached account, which was forcing a
  full re-auth on every removal.

## 2.0.0 — 2026-11-28

Everything since the first release. Major, because two changes need action from
anyone already running it.

### Breaking

- **The image is now `ghcr.io/<owner>/plexcleaner`**, not `plexcleaning`. It was
  derived from the repository name while the app, the CLI and the compose
  service were all `plexcleaner`. Update the `image:` line in your compose file;
  the new package needs its visibility set once. The old one keeps working until
  you delete it.
- **Settings saved in the web UI now outrank environment variables.** Config is
  layered: built-in defaults, then an optional `config.yaml`, then environment
  variables, then what you save in the portal. Changing a variable in Container
  Manager has no effect on a setting you have since saved in the UI — the
  Settings page badges those and offers a reset.

### Added

- **Web settings portal.** Everything is editable in the browser and applies
  immediately, with no container restart. A first-run wizard tests each service
  as you enter it and can discover your Plex libraries.
- **Per-service deep links** under each media title — Plex, Tautulli,
  Sonarr/Radarr, Seerr, TMDB, IMDb — so you can look at something before
  deleting it.
- **Sortable columns** throughout the media table, both directions, replacing
  the old sort dropdown.
- **Codec, bitrate and resolution** columns, with a *Not HEVC* filter. Combined
  with the minimum-size filter this is the re-encode shortlist.
- **Minimum-size filter** and a running total of whatever is filtered.
- **Password recovery** that does not cost you the rest of your configuration:
  `plexcleaner reset-password`, or `PLEXCLEANER_RESET_PASSWORD=true` where
  editing an environment variable is easier than opening a shell.
- **`scripts/spacereport.py`** — where the space went, biggest first, from the
  \*arrs instantly or from a disk walk, including files nothing is tracking.
- **`scripts/reencode.py`** — transcode oversized files to HEVC, verifying the
  output before replacing anything.
- **`scripts/regrab.py`** — make Radarr or Sonarr fetch a smaller release
  instead of spending CPU.
- Multi-arch images (amd64 and arm64) and a `PUID`/`PGID`/`UMASK` entrypoint, so
  Synology and other NAS hardware work without fighting file ownership.

### Fixed

- **A failing step no longer aborts the whole execution with a 500.** The Plex
  user operations go through plexapi, which raises its own exception types;
  those escaped the step handler and the route. They are now recorded as a
  failed step. The plan is also always finalised, where before an escape left it
  stuck in `executing`, which could not be retried or cancelled.
- A user Plex cannot resolve now reports which usernames Plex *does* know, which
  is almost always the cause.
- Plex deep links no longer need a re-scan: the machine identifier is resolved on
  demand and cached, and a failure is cached briefly so an unreachable Plex
  cannot make every page load pay a connection timeout.
- CSRF is enforced on state-changing requests whether or not a password is set.
- The `latest` image tag is pinned to the `main` branch by name rather than to
  whichever branch GitHub considers default.

### Database

- `media_item` gains `video_codec`, `video_resolution`, `audio_codec` and
  `bitrate_kbps`. Existing databases are migrated automatically on startup;
  rows are preserved and the new columns fill in on the next scan.

## 1.0.0 — 2026-08-17

First release. Cross-references Plex, Tautulli, Sonarr, Radarr and Seerr to find
media nobody has watched and users who have stopped logging in, then removes them
from every service in one coordinated pass. Dry run by default, with a
scan/plan/review/execute flow, per-run caps, pre-delete snapshots, a permanent
keep list and a full audit log.
