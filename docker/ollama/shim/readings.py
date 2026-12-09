"""Raw container readings for the shim, free of any web framework so they test on their own."""
from __future__ import annotations

import os
from pathlib import Path


def read_cpu_usec(cgroup_dir: Path) -> int | None:
    """Total CPU time of every process in this container (cgroup v2), in microseconds."""
    try:
        for line in (cgroup_dir / "cpu.stat").read_text().splitlines():
            key, _, value = line.partition(" ")
            if key == "usage_usec":
                return int(value)
    except (OSError, ValueError):
        pass
    return None


def cpu_seconds_between(start_usec: int | None, end_usec: int | None) -> float | None:
    """CPU seconds between two readings; None if either is missing or the counter went back."""
    if start_usec is None or end_usec is None or end_usec < start_usec:
        return None
    return (end_usec - start_usec) / 1e6


def allotted_vcpus(cgroup_dir: Path) -> float:
    """vCPUs this container may use: the CPUs it may run on (compose `cpuset:`), capped by
    the compose `cpus:` quota if one is set (ADR-008 §7.3)."""
    vcpus = float(usable_cpus())
    try:
        quota, period = (cgroup_dir / "cpu.max").read_text().split()
        if quota != "max":
            return min(vcpus, int(quota) / int(period))
    except (OSError, ValueError):
        pass
    return vcpus


def usable_cpus() -> int:
    """CPUs this process may run on (the cpuset), else all CPUs of the VM."""
    try:
        return len(os.sched_getaffinity(0)) or 1
    except (AttributeError, OSError):  # sched_getaffinity is Linux-only
        return os.cpu_count() or 1
