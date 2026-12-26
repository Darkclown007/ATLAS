import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.system.server import (
    get_cpu_usage,
    get_disk_usage,
    get_gpu_info,
    get_memory_usage,
    get_running_processes,
)


def test_cpu_usage():
    cpu = get_cpu_usage()

    assert 0 <= cpu["cpu_usage_percent"] <= 100
    assert cpu["logical_processors"] >= 1


def test_memory_usage():
    memory = get_memory_usage()

    assert 0 < memory["used_gb"] < memory["total_gb"]


def test_disk_usage():
    drives = get_disk_usage()

    assert drives
    assert all(0 <= drive["usage_percent"] <= 100 for drive in drives)


@pytest.mark.parametrize("sort_by, column", [("cpu", "cpu_percent"), ("memory", "memory_mb")])
def test_processes_are_ranked(sort_by, column):
    values = [p[column] for p in get_running_processes(5, sort_by)]

    assert len(values) == 5
    assert values == sorted(values, reverse=True)
    assert values[0] > 0


def test_unknown_process_order_is_refused():
    with pytest.raises(ToolError):
        get_running_processes(5, "name")


def test_gpu_info_reports_a_card_or_a_reason():
    gpu = get_gpu_info()

    assert gpu.get("gpus") or gpu.get("error")
