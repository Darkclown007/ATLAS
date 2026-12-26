import asyncio

import pytest

from app.core.checkup import GOOD, PROBLEM, UNKNOWN, WARNING, run_checkup
from app.core.mcp_manager import ToolExecutionError

HEALTHY = {
    "get_cpu_usage": {"cpu_usage_percent": 12.0},
    "get_memory_usage": {"usage_percent": 45.0, "available_gb": 17.3, "total_gb": 31.5},
    "get_running_processes": [
        {"name": "svchost.exe", "cpu_percent": 9.0, "memory_mb": 4096.0},
        {"name": "vmmemWSL", "cpu_percent": 0.0, "memory_mb": 3072.0},
        {"name": "chrome.exe", "cpu_percent": 4.0, "memory_mb": 2048.0},
        {"name": "python.exe", "cpu_percent": 3.0, "memory_mb": 500.0},
    ],
    "get_disk_usage": [
        {"drive": "C:\\", "usage_percent": 85.6, "free_gb": 137.0, "total_gb": 951.0,
         "read_only": False},
        {"drive": "E:\\", "usage_percent": 100.0, "free_gb": 0.0, "total_gb": 4.0,
         "read_only": True},
    ],
    "get_gpu_info": {"gpus": [
        {"name": "NVIDIA RTX", "temperature_celsius": 47.0, "utilization_percent": 3.0},
    ]},
    "check_internet_connection": {
        "connected": True, "dns_working": True, "latency_ms": 18.0,
        "conclusion": "The internet connection is working.",
    },
}


def check(**changes):
    readings = {**HEALTHY, **changes}

    async def run_tool(name, arguments):
        if isinstance(readings[name], Exception):
            raise readings[name]

        return readings[name]

    report = asyncio.run(run_checkup(run_tool))

    return report, {finding.subject: finding for finding in report.findings}


def test_a_healthy_pc():
    report, found = check()

    assert report.headline == "No problems found"
    # The full DVD in drive E is not a problem, so it is not listed.
    assert list(found) == ["Processor", "Memory", "Disk C:", "Graphics card", "Internet"]
    assert {f.level for f in report.findings} == {GOOD}
    assert not any(f.advice for f in report.findings)


def test_full_memory_names_what_to_close():
    _, found = check(
        get_memory_usage={"usage_percent": 93.0, "available_gb": 2.1, "total_gb": 31.5}
    )
    memory = found["Memory"]

    assert memory.level == PROBLEM
    assert "svchost (4.0 GB)" in memory.summary
    # Windows itself and ATLAS are never on the list of things to close.
    assert "svchost" not in memory.advice and "python" not in memory.advice
    assert "chrome" in memory.advice
    assert "wsl --shutdown" in memory.advice


@pytest.mark.parametrize("name, reading, subject, level", [
    ("get_cpu_usage", {"cpu_usage_percent": 80.0}, "Processor", WARNING),
    ("get_disk_usage", [{"drive": "C:\\", "usage_percent": 96.0, "free_gb": 9.0,
                         "total_gb": 237.0}], "Disk C:", PROBLEM),
    ("get_gpu_info", {"gpus": [{"name": "X", "temperature_celsius": 88.0,
                                "utilization_percent": None}]}, "Graphics card", PROBLEM),
    ("get_gpu_info", {"gpus": []}, "Graphics card", UNKNOWN),
    ("get_gpu_info", {"error": "nvidia-smi not found"}, "Graphics card", UNKNOWN),
    ("check_internet_connection", {"connected": False, "dns_working": False,
     "latency_ms": None, "conclusion": "There is no internet connection."},
     "Internet", PROBLEM),
    ("check_internet_connection", {"connected": True, "dns_working": False,
     "latency_ms": 20.0, "conclusion": "DNS name lookup is failing."},
     "Internet", PROBLEM),
    ("check_internet_connection", {"connected": True, "dns_working": True,
     "latency_ms": 450.0, "conclusion": "Working."}, "Internet", WARNING),
])
def test_each_rule(name, reading, subject, level):
    report, found = check(**{name: reading})

    assert found[subject].level == level
    # The most serious finding comes first.
    assert report.findings[0].subject == subject
    assert bool(found[subject].advice) == (level != UNKNOWN)


def test_a_tool_that_fails_does_not_stop_the_others():
    report, found = check(
        get_disk_usage=ToolExecutionError("Server 'system' is not connected."),
        get_running_processes=ToolExecutionError("timed out"),
        get_memory_usage={"usage_percent": 93.0, "available_gb": 2.1, "total_gb": 31.5},
    )

    assert found["Disk"].level == UNKNOWN
    assert "not connected" in found["Disk"].summary
    assert found["Memory"].level == PROBLEM
    assert report.headline == "1 problem found, 1 not checked"
    assert "Memory (problem): 93% in use" in report.as_text()


def test_nothing_could_be_read():
    report, _ = check(**{name: ToolExecutionError("gone") for name in HEALTHY})

    assert report.headline == "The check-up could not read this PC"
