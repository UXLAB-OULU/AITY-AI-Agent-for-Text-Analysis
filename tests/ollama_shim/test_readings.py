"""Raw cgroup readings of the shim (the formula is tested in tests/aity_web/test_aity_cpu_model.py)."""
import readings
from readings import allotted_vcpus, cpu_seconds_between, read_cpu_usec


def test_read_cpu_usec(tmp_path):
    (tmp_path / "cpu.stat").write_text("usage_usec 123456\nuser_usec 100\n")
    assert read_cpu_usec(tmp_path) == 123456
    (tmp_path / "cpu.stat").write_text("user_usec 100\n")          # usage_usec line missing
    assert read_cpu_usec(tmp_path) is None
    assert read_cpu_usec(tmp_path / "missing") is None


def test_cpu_seconds_between():
    assert cpu_seconds_between(1_000_000, 3_500_000) == 2.5
    assert cpu_seconds_between(None, 5) is None
    assert cpu_seconds_between(5, None) is None
    assert cpu_seconds_between(10, 5) is None                       # counter went backwards


def test_allotted_vcpus(tmp_path, monkeypatch):
    monkeypatch.setattr(readings, "usable_cpus", lambda: 8)
    (tmp_path / "cpu.max").write_text("400000 100000\n")
    assert allotted_vcpus(tmp_path) == 4.0
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert allotted_vcpus(tmp_path) == 8.0
    assert allotted_vcpus(tmp_path / "missing") == 8.0              # no cpu.max file


def test_allotted_vcpus_respects_the_cpuset(tmp_path, monkeypatch):
    """ADR-008: compose `cpuset: "0-4"` on an 8-vCPU VM reports 5, not 8; a smaller quota wins."""
    monkeypatch.setattr(readings, "usable_cpus", lambda: 5)
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert allotted_vcpus(tmp_path) == 5.0
    (tmp_path / "cpu.max").write_text("250000 100000\n")
    assert allotted_vcpus(tmp_path) == 2.5
    (tmp_path / "cpu.max").write_text("800000 100000\n")         # quota above the cpuset
    assert allotted_vcpus(tmp_path) == 5.0


def test_usable_cpus_counts_the_affinity_mask(monkeypatch):
    monkeypatch.setattr(readings.os, "sched_getaffinity", lambda pid: {0, 1, 2, 3, 4}, raising=False)
    assert readings.usable_cpus() == 5
    monkeypatch.delattr(readings.os, "sched_getaffinity", raising=False)  # e.g. macOS
    monkeypatch.setattr(readings.os, "cpu_count", lambda: 8)
    assert readings.usable_cpus() == 8
