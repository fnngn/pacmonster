# Pacmonster 1.0.1

Pacmonster 1.0.1 adds Locksmith for package database search and lock recovery,
and improves update throughput while keeping package-manager operations
conservative and resource-bounded.

## What changed

- Added Locksmith to the main TUI menu after Ghosthunter.
- Added removal of Pacmonster's own stale update lock, with confirmation.
- Added installed package inspection and case-insensitive search by package
  name or version, across supported running hosts and LXC containers or scoped
  to one target.
- Added native package version holds for APT and DNF. Locks are limited to
  versions verified as currently installed. Exact-version locking is reported
  unsupported for pacman.
- Bounded DNF's parallel package downloads to two per target.
- Kept a single package-manager transaction per system and retained CPU,
  memory, system-load, and global worker limits. In-progress operations are
  allowed to finish when capacity is reduced.
- Improved Locksmith CLI documentation and coverage for package operations
  and DNF update command construction.

## Supported scope and cautions

Locksmith only clears Pacmonster's own lock file; it does not remove native
package-manager locks. Confirm that no Pacmonster update or restore is running
before clearing it. Package database search and version holds support running
Linux hosts and Proxmox LXC containers with APT, DNF, or pacman; pacman does
not offer a native exact-version hold. Existing update support for Linux hosts
and LXC containers remains unchanged.
