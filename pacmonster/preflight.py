import subprocess

THIN_POOL_WARN_PERCENT = 80.0
THIN_POOL_BLOCK_PERCENT = 90.0
MIN_ROOT_FREE_MIB = 1024
PROBE_TIMEOUT_SECONDS = 30
TRIM_TIMEOUT_SECONDS = 600


def _run(command, timeout=PROBE_TIMEOUT_SECONDS):
    """Run a probe command and return its completed process, or None on failure."""

    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def thin_pool_usage():
    """Return (name, data_percent, metadata_percent) for each LVM thin pool."""

    result = _run(
        ["lvs", "--noheadings", "--separator", ",", "-o",
         "lv_name,lv_attr,data_percent,metadata_percent"]
    )
    if result is None or result.returncode != 0:
        return []

    pools = []
    for line in result.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 4 or not fields[1].startswith("t"):
            continue
        try:
            pools.append((fields[0], float(fields[2]), float(fields[3])))
        except ValueError:
            continue
    return pools


def thin_pool_problem():
    """Return a blocking description if any thin pool is nearly full, else None."""

    for name, data, metadata in thin_pool_usage():
        worst = max(data, metadata)
        if worst >= THIN_POOL_BLOCK_PERCENT:
            return (
                f"thin pool '{name}' is {worst:.0f}% full; a full pool turns "
                "container filesystems read-only"
            )
    return None


def thin_pool_warning():
    """Return a non-blocking warning if any thin pool is filling up, else None."""

    for name, data, metadata in thin_pool_usage():
        worst = max(data, metadata)
        if THIN_POOL_WARN_PERCENT <= worst < THIN_POOL_BLOCK_PERCENT:
            return f"thin pool '{name}' is {worst:.0f}% full"
    return None


def container_problem(container_id):
    """Return why an LXC cannot be updated safely, or None when it looks healthy."""

    mounts = _run(["pct", "exec", str(container_id), "--", "cat", "/proc/mounts"])
    if mounts is None or mounts.returncode != 0:
        return "cannot inspect container filesystem"

    for line in mounts.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[1] == "/":
            options = fields[3].split(",")
            if "ro" in options or "emergency_ro" in options:
                return "root filesystem is read-only; run `pct fsck` and restart it"

    usage = _run(["pct", "exec", str(container_id), "--", "df", "-Pk", "/"])
    if usage is not None and usage.returncode == 0:
        try:
            available_kib = int(usage.stdout.splitlines()[-1].split()[3])
        except (IndexError, ValueError):
            return None
        if available_kib < MIN_ROOT_FREE_MIB * 1024:
            return (
                f"only {available_kib // 1024} MiB free on root filesystem; "
                "resize it with `pct resize`"
            )
    return None


def check_actions(actions):
    """Split planned actions into safe ones and (action, reason) skips."""

    safe = []
    skipped = []
    pool_problem = None
    if any(action.get("kind") == "lxc" for action in actions):
        pool_problem = thin_pool_problem()

    for action in actions:
        if action.get("kind") != "lxc":
            safe.append(action)
            continue
        reason = pool_problem or container_problem(action["id"])
        if reason:
            skipped.append((action, reason))
        else:
            safe.append(action)
    return safe, skipped


def trim_container(container_id):
    """Return freed thin-pool space of an LXC to the pool; failures are ignored."""

    _run(["pct", "fstrim", str(container_id)], timeout=TRIM_TIMEOUT_SECONDS)
