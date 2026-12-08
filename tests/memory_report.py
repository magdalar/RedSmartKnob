"""Memory use of a test run, reported at the end and in tests/output/memory.json.

- Per test, the firmware's and Xvfb's peak resident memory (VmHWM), recorded by
  the fixtures in conftest.py as user properties, so they reach the controller
  from pytest-xdist workers too.
- For the whole run, the peak of the summed PSS (proportional set size: shared
  pages split between the processes using them) of every process the run
  started: pytest workers, firmwares, Xvfb servers. Sampled twice a second by
  the controller, so short spikes between samples can be missed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import threading
import time

import pytest

OUTPUT = Path(__file__).parent / "output" / "memory.json"
INTERVAL = 0.5


def _children_map() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            stat = Path(entry.path, "stat").read_text()
        except OSError:
            continue
        ppid = int(stat.rsplit(")", 1)[1].split()[1])
        children.setdefault(ppid, []).append(int(entry.name))
    return children


def _descendants(pid: int) -> list[int]:
    children, out, todo = _children_map(), [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(children.get(p, []))
    return out


def _pss_kb(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if line.startswith("Pss:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


class Sampler(threading.Thread):

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.root = os.getpid()
        self.stop = threading.Event()
        self.peak_kb = 0
        self.peak_processes = 0
        self.peak_at = 0.0
        self.start_time = time.monotonic()

    def run(self) -> None:
        while not self.stop.wait(INTERVAL):
            pids = _descendants(self.root)
            total = sum(_pss_kb(p) for p in pids)
            if total > self.peak_kb:
                self.peak_kb, self.peak_processes = total, len(pids)
                self.peak_at = time.monotonic() - self.start_time


class MemoryReport:

    def __init__(self, controller: bool) -> None:
        self.tests: dict[str, dict[str, int]] = {}
        self.sampler = Sampler() if controller else None

    def pytest_sessionstart(self) -> None:
        if self.sampler:
            self.sampler.start()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when != "teardown":
            return
        props = {
            k: v
            for k, v in report.user_properties
            if k in ("firmware_peak_kb", "xvfb_peak_kb") and v
        }
        if props:
            self.tests[report.nodeid] = props

    def pytest_terminal_summary(self, terminalreporter) -> None:
        if not self.sampler:
            return
        self.sampler.stop.set()
        self.sampler.join(timeout=2)
        firmware = sorted(
            (
                (v["firmware_peak_kb"], k)
                for k, v in self.tests.items()
                if "firmware_peak_kb" in v
            ),
            reverse=True,
        )
        xvfb = [
            v["xvfb_peak_kb"]
            for v in self.tests.values()
            if "xvfb_peak_kb" in v
        ]
        summary = {
            "run_peak_pss_kb": self.sampler.peak_kb,
            "run_peak_processes": self.sampler.peak_processes,
            "run_peak_at_s": round(self.sampler.peak_at, 1),
            "firmware_peak_rss_kb": {
                "max": firmware[0][0] if firmware else 0,
                "median": statistics.median(f for f, _ in firmware)
                if firmware
                else 0,
            },
            "xvfb_peak_rss_kb": {"max": max(xvfb, default=0)},
            "tests": self.tests,
        }
        OUTPUT.parent.mkdir(exist_ok=True)
        OUTPUT.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")

        mb = lambda kb: f"{kb / 1024:.0f} MB"  # noqa: E731
        tr = terminalreporter
        tr.section("memory")
        tr.write_line(
            f"run peak (PSS of all processes it started): {mb(self.sampler.peak_kb)}, "
            f"{self.sampler.peak_processes} processes, at {self.sampler.peak_at:.0f}s"
        )
        if firmware:
            tr.write_line(
                f"firmware peak RSS: max {mb(firmware[0][0])}, "
                f"median {mb(summary['firmware_peak_rss_kb']['median'])}; "
                f"Xvfb max {mb(summary['xvfb_peak_rss_kb']['max'])}"
            )
            for kb, nodeid in firmware[:3]:
                tr.write_line(f"  {mb(kb):>7}  {nodeid}")
        tr.write_line(
            f"details: {OUTPUT.relative_to(Path.cwd()) if OUTPUT.is_relative_to(Path.cwd()) else OUTPUT}"
        )


def pytest_configure(config: pytest.Config) -> None:
    controller = not hasattr(config, "workerinput")
    config.pluginmanager.register(
        MemoryReport(controller), "memory_report_plugin"
    )
