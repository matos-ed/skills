# macOS

Read `common-rules.md` first. Tiers and approval rules apply here unchanged.

## Measure (read-only)

Free space on the volume that holds user data — not `/`, which is the sealed system snapshot:

```bash
df -h /System/Volumes/Data
```

Then size the usual suspects with `du -sk` (kilobytes, easy to sort):

```bash
du -sk ~/Library/* ~/.[a-z]* 2>/dev/null | sort -nr | head -25
```

Drill into the biggest with `du -d2 -k <dir> | sort -nr | head`. The main places:

| Location | What lives there |
|---|---|
| `~/Library/Caches`, `~/.npm`, `~/.yarn`, `~/.cache` | Tool and app caches |
| `~/Library/Developer` | Xcode: `DerivedData`, `Archives`, `CoreSimulator/Devices` |
| `~/Library/Android/sdk` | Android: `system-images`, `ndk`, `emulator`, `platforms` |
| `~/Library/Containers/com.docker.docker` | Docker Desktop's disk image |
| `~/Library/Application Support` | App data, including leftovers of removed apps |
| `~/Downloads`, project folders | `node_modules`, build output, saved web pages |

Things `du` on the home folder **does not see**:

- **Simulator runtimes** are separate APFS volumes. List them with `xcrun simctl runtime list` and `diskutil apfs list`.
- **Local snapshots**: `tmutil listlocalsnapshots /`. Only Time Machine snapshots are worth removing; `com.apple.os.update-*` are the OS's.
- **Protected folders** may be skipped silently without Full Disk Access.

Gaps between folder totals and the whole usually come from these, or from an output-rewriting wrapper (use its raw mode).

## Targets

### Tier A — rebuildable

| Target | Command |
|---|---|
| Yarn cache | `yarn cache clean` |
| npm cache | `npm cache clean --force` |
| npx temp packages | `rm -rf ~/.npm/_npx` |
| CocoaPods cache | `pod cache clean --all` |
| Unavailable simulators | `xcrun simctl delete unavailable` |
| Xcode DerivedData | `rm -rf ~/Library/Developer/Xcode/DerivedData/*` |
| Docker stopped containers, unused images, build cache older than N hours | `docker container prune -f --filter until=336h`, `docker image prune -a -f --filter until=336h`, `docker builder prune -f --filter until=336h` |

Docker's `until` filter uses **creation** time (rule 4). Plain `docker system prune` also removes every stopped container regardless of age.

### Tier B — name each item

- **Simulator runtimes**: `xcrun simctl runtime list`, then `xcrun simctl runtime delete <id>`. The listing can lag; list again before retrying. Keep the newest runtime and any the user tests on.
- **Android SDK**: `system-images`, `ndk/<version>`, old `platforms` and `build-tools` — remove versions no project uses, through the SDK Manager or by exact path.
- **Xcode Archives**: confirm none is still needed to publish.
- **Old `node_modules`**: list by size and last-modified, user names the projects.
- **Leftover app data** of apps no longer installed (check `/Applications` first): `~/Library/Containers/<id>`, `~/Library/Application Support/<app>`.
- **Aerial wallpapers**: `~/Library/Application Support/com.apple.wallpaper/aerials` (macOS downloads them again).

### Tier C — list, user picks

- **Docker volumes**: Docker keeps no last-use date, only creation. `docker volume ls -f dangling=true`, inspect `CreatedAt`, separate anonymous (64-hex name) from named volumes. Named volumes often hold databases. Delete by exact name with `docker volume rm`; never `--volumes` or `volume prune` on a blanket yes.
- `~/Downloads`, project data, app profiles (browser, editor), VM disks of apps such as Claude, CrossOver, Parallels.

## Docker procedure

1. Check the daemon answers, with a time limit — macOS has no `timeout`, so run `docker info` in the background and kill it after ~20 s.
2. Not answering: quit Docker Desktop (`osascript -e 'quit app "Docker"'`), kill a stale `com.docker.backend` if one stays, `open -a Docker`, wait for `docker info` to succeed (poll, do not sleep blindly).
3. `docker system df` first and show it. Then prune tier A.
4. After deleting volumes or images, host free space may not move until the disk image is compacted: Docker Desktop → Settings → Resources → Disk image.

## Scheduling

`launchd`, not a session scheduler. See `macos-schedule.md`. The job runs `scripts/macos-clean.sh --apply`, which covers **tier A only** and writes a size report for tiers B and C.

`scripts/macos-clean.sh` without `--apply` is a dry run: it prints what would run and the report, and deletes nothing.
