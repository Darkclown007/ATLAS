"""The PC check-up: reads the computer through MCP tools and judges the readings.

The rules are fixed and written below, so that the result is quick, is the same every
time and does not need the language model.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.mcp_manager import ToolExecutionError

# How serious a finding is, the most serious first.
PROBLEM = "problem"
WARNING = "warning"
UNKNOWN = "unknown"  # could not be checked
GOOD = "good"
ORDER = (PROBLEM, WARNING, UNKNOWN, GOOD)

# Percentages, unless the name says otherwise. (warning, problem)
CPU_LIMITS = (75, 90)
MEMORY_LIMITS = (80, 90)
DISK_LIMITS = (90, 95)
GPU_CELSIUS_LIMITS = (80, 87)
SLOW_CONNECTION_MS = 200

# Never suggest closing these: Windows needs the first group, ATLAS the last line.
KEEP_OPEN = {
    "system", "registry", "memory compression", "memcompression", "svchost.exe",
    "dwm.exe", "csrss.exe", "lsass.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "smss.exe", "explorer.exe", "msmpeng.exe", "secure system", "fontdrvhost.exe",
    "searchindexer.exe", "wmiprvse.exe", "spoolsv.exe",
    "python.exe", "pythonw.exe", "ollama.exe", "ollama app.exe", "llama-server.exe",
}
# Programs whose file name does not say what they are.
KNOWN_PROGRAMS = {
    "vmmemwsl": "WSL",
    "vmmem": "a virtual machine",
    "ollama.exe": "Ollama",
    "llama-server.exe": "Ollama",
}


@dataclass
class Finding:
    subject: str       # what was checked, such as "Memory"
    level: str
    summary: str       # what was found
    advice: str = ""   # what to do about it


@dataclass
class Report:
    findings: list[Finding]
    finished: datetime = field(default_factory=datetime.now)

    @property
    def headline(self) -> str:
        count = {level: sum(f.level == level for f in self.findings) for level in ORDER}
        parts = []

        if count[PROBLEM]:
            parts.append(_plural(count[PROBLEM], "problem"))
        if count[WARNING]:
            parts.append(_plural(count[WARNING], "warning"))

        if parts:
            text = " and ".join(parts) + " found"
        elif count[GOOD]:
            text = "No problems found"
        else:
            text = "The check-up could not read this PC"

        if count[UNKNOWN] and count[GOOD] + count[WARNING] + count[PROBLEM]:
            text += f", {count[UNKNOWN]} not checked"

        return text

    def as_text(self) -> str:
        """The report for a message or a note."""
        lines = [f"ATLAS check-up, {self.finished:%d %B %Y, %H:%M}", self.headline, ""]

        for finding in self.findings:
            lines.append(f"{finding.subject} ({finding.level}): {finding.summary}")

            if finding.advice:
                lines.append(f"  What to do: {finding.advice}")

        return "\n".join(lines)


ToolRunner = Callable[[str, dict], Awaitable[Any]]


async def run_checkup(run_tool: ToolRunner) -> Report:
    """Check everything. ``run_tool`` runs one MCP tool and returns its data."""

    async def read(tool: str, **arguments) -> Any:
        try:
            data = await run_tool(tool, arguments)
        except ToolExecutionError as error:
            return error

        # Some tools report trouble in their result.
        if isinstance(data, dict) and data.get("error"):
            return ToolExecutionError(str(data["error"]))

        return data

    # On its own and first: the other readings use the processor themselves.
    cpu = await read("get_cpu_usage")
    busy, memory, largest, disks, gpu, internet = await asyncio.gather(
        read("get_running_processes", sort_by="cpu", limit=8),
        read("get_memory_usage"),
        read("get_running_processes", sort_by="memory", limit=12),
        read("get_disk_usage"),
        read("get_gpu_info"),
        read("check_internet_connection"),
    )

    findings = [
        _judge("Processor", lambda: check_cpu(cpu, busy), cpu),
        _judge("Memory", lambda: check_memory(memory, largest), memory),
        *check_disks(disks),
        _judge("Graphics card", lambda: check_gpu(gpu), gpu),
        _judge("Internet", lambda: check_internet(internet), internet),
    ]
    findings.sort(key=lambda finding: ORDER.index(finding.level))

    return Report(findings)


def _judge(subject: str, check: Callable[[], Finding], reading: Any) -> Finding:
    if isinstance(reading, Exception):
        return Finding(subject, UNKNOWN, f"This could not be checked. {reading}")

    return check()


def check_cpu(cpu: dict, programs: Any) -> Finding:
    percent = cpu["cpu_usage_percent"]
    level = _level(percent, CPU_LIMITS)
    summary = f"{percent:.0f}% busy at the moment."

    if level == GOOD:
        return Finding("Processor", level, summary)

    return Finding(
        "Processor", level, summary + _users(
            programs, lambda p: p["cpu_percent"], "%"
        ),
        "If it stays this busy, close what you do not need"
        f"{_closable(programs)}. A short peak is normal.",
    )


def check_memory(memory: dict, programs: Any) -> Finding:
    percent = memory["usage_percent"]
    level = _level(percent, MEMORY_LIMITS)
    summary = (
        f"{percent:.0f}% in use, {memory['available_gb']:.1f} of "
        f"{memory['total_gb']:.1f} GB free."
    )

    if level == GOOD:
        return Finding("Memory", level, summary)

    advice = f"Close what you do not need{_closable(programs)}."

    if any(p["name"].lower() == "vmmemwsl" for p in _listed(programs)[:5]):
        advice += (
            " WSL keeps memory until it is shut down: save your work in it, then run "
            "'wsl --shutdown'."
        )

    return Finding(
        "Memory", level, summary + _users(
            programs, lambda p: p["memory_mb"] / 1024, " GB", 1
        ), advice
    )


def check_disks(disks: Any) -> list[Finding]:
    if isinstance(disks, Exception):
        return [_judge("Disk", lambda: None, disks)]

    findings = []

    for disk in disks:
        # A DVD or a mounted image is always full.
        if disk.get("read_only"):
            continue

        level = _level(disk["usage_percent"], DISK_LIMITS)
        advice = "" if level == GOOD else (
            "Open Windows Settings, System, Storage to see what takes the space, and "
            "turn on Storage Sense. Empty the Recycle Bin and move large files elsewhere."
        )
        findings.append(Finding(
            f"Disk {disk['drive'].rstrip(chr(92))}", level,
            f"{disk['usage_percent']:.0f}% full, {disk['free_gb']:.0f} of "
            f"{disk['total_gb']:.0f} GB free.",
            advice,
        ))

    return findings or [Finding("Disk", UNKNOWN, "No drive could be read.")]


def check_gpu(gpu: dict) -> Finding:
    subject = "Graphics card"

    if not gpu["gpus"]:
        return Finding(subject, UNKNOWN, "No NVIDIA graphics card was found.")

    # With more than one card, the hottest one matters.
    card = max(gpu["gpus"], key=lambda c: c["temperature_celsius"] or 0)
    degrees = card["temperature_celsius"]

    if degrees is None:
        return Finding(subject, UNKNOWN, f"{card['name']} does not report a temperature.")

    level = _level(degrees, GPU_CELSIUS_LIMITS)
    summary = f"{card['name']} is at {degrees:.0f} °C"

    if card["utilization_percent"] is not None:
        summary += f" and {card['utilization_percent']:.0f}% busy"

    return Finding(subject, level, summary + ".", "" if level == GOOD else (
        "Make sure the air vents are free and clean, and put a laptop on a hard, flat "
        "surface. Closing games or AI programs lets it cool down."
    ))


def check_internet(internet: dict) -> Finding:
    subject = "Internet"

    if not internet["connected"]:
        return Finding(subject, PROBLEM, internet["conclusion"], (
            "Check that Wi-Fi is on or the cable is in, then restart the router. On a "
            "public network, open a web page to see if you must sign in."
        ))

    if not internet["dns_working"]:
        return Finding(subject, PROBLEM, internet["conclusion"], (
            "Websites will not open by name. Restart the router, or set another DNS "
            "server, such as 1.1.1.1, in the network settings of Windows."
        ))

    delay = internet["latency_ms"]

    if delay is not None and delay > SLOW_CONNECTION_MS:
        return Finding(
            subject, WARNING, f"Connected, but slow to respond ({delay:.0f} ms).",
            "Move closer to the router or use a cable, and pause large downloads.",
        )

    detail = "" if delay is None else f" It responds in {delay:.0f} ms."

    return Finding(subject, GOOD, f"Connected and working.{detail}")


# ----------------------------------------------------------------------
# Wording
# ----------------------------------------------------------------------

def _level(value: float, limits: tuple[float, float]) -> str:
    warning, problem = limits

    return PROBLEM if value >= problem else WARNING if value >= warning else GOOD


def _listed(programs: Any) -> list[dict]:
    """The programs, or none if that reading failed."""
    return [] if isinstance(programs, Exception) else programs


def _users(
    programs: Any, amount: Callable[[dict], float], unit: str, decimals: int = 0
) -> str:
    top = [p for p in _listed(programs)[:3] if amount(p)]

    if not top:
        return ""

    return " The largest users are " + _join(
        [f"{_name(p)} ({amount(p):.{decimals}f}{unit})" for p in top]
    ) + "."


def _closable(programs: Any) -> str:
    names = [
        _name(p) for p in _listed(programs) if p["name"].lower() not in KEEP_OPEN
    ]

    return f", for example {_join(list(dict.fromkeys(names))[:3], 'or')}" if names else ""


def _name(program: dict) -> str:
    name = program["name"]

    return KNOWN_PROGRAMS.get(name.lower(), name.removesuffix(".exe"))


def _join(items: list[str], word: str = "and") -> str:
    if len(items) < 2:
        return "".join(items)

    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"
