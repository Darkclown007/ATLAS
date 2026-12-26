import csv
import io
import time

import psutil

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import READ_ONLY, run_command

mcp = MCPServer("ATLAS System Intelligence")

# How long to watch processes for, so that CPU figures mean something.
PROCESS_SAMPLE_SECONDS = 0.5


@mcp.tool(
    description="Retrieves CPU utilisation and processor information.",
    annotations=READ_ONLY,
)
def get_cpu_usage() -> dict:

    cpu_usage = psutil.cpu_percent(interval=1)

    cpu_count = psutil.cpu_count(logical=True)

    cpu_frequency = psutil.cpu_freq()

    return {
        "cpu_usage_percent": cpu_usage,
        "logical_processors": cpu_count,
        "physical_cores": psutil.cpu_count(logical=False),
        "frequency_mhz": round(cpu_frequency.current, 2)
        if cpu_frequency else None
    }


@mcp.tool(
    description="Retrieves RAM utilisation information.",
    annotations=READ_ONLY,
)
def get_memory_usage() -> dict:

    memory = psutil.virtual_memory()

    return {
        "total_gb": round(memory.total / (1024 ** 3), 2),
        "available_gb": round(memory.available / (1024 ** 3), 2),
        "used_gb": round(memory.used / (1024 ** 3), 2),
        "usage_percent": memory.percent
    }


@mcp.tool(
    description="Retrieves storage utilisation of all available drives.",
    annotations=READ_ONLY,
)
def get_disk_usage() -> list:

    drives = []

    for partition in psutil.disk_partitions():

        try:

            usage = psutil.disk_usage(partition.mountpoint)

            drives.append({
                "drive": partition.device,
                "total_gb": round(usage.total / (1024 ** 3), 2),
                "used_gb": round(usage.used / (1024 ** 3), 2),
                "free_gb": round(usage.free / (1024 ** 3), 2),
                "usage_percent": usage.percent,
                # True for a DVD or a mounted disc image, which is always full.
                "read_only": "ro" in partition.opts.split(",")
            })

        except (PermissionError, OSError):
            continue

    return drives


@mcp.tool(
    description=(
        "Retrieves the programs using the most CPU or memory. Set sort_by to "
        "'cpu' or 'memory'. Processes of the same program are added together."
    ),
    annotations=READ_ONLY,
)
def get_running_processes(limit: int = 10, sort_by: str = "cpu") -> list:

    if sort_by not in ("cpu", "memory"):
        raise ToolError("sort_by must be 'cpu' or 'memory'.")

    processes = list(psutil.process_iter())

    # The first CPU reading of a process is always 0. Take one, wait, then
    # read again below to get the usage over that interval.
    if sort_by == "cpu":

        for process in processes:

            try:

                with process.oneshot():
                    process.cpu_percent()

            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        time.sleep(PROCESS_SAMPLE_SECONDS)

    processors = psutil.cpu_count(logical=True) or 1
    programs = {}

    for process in processes:

        # Process 0 on Windows is the idle time, not a program.
        if process.pid == 0:
            continue

        try:

            with process.oneshot():
                name = process.name()
                cpu = process.cpu_percent() / processors if sort_by == "cpu" else 0
                memory = process.memory_info().rss

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

        program = programs.setdefault(
            name,
            {"name": name, "processes": 0, "cpu": 0.0, "memory": 0, "pids": []}
        )

        program["processes"] += 1
        program["cpu"] += cpu
        program["memory"] += memory
        program["pids"].append(process.pid)

    ranked = sorted(
        programs.values(),
        key=lambda program: program[sort_by],
        reverse=True
    )

    limit = max(1, min(limit, 50))

    return [
        {
            "name": program["name"],
            "processes": program["processes"],
            **({"cpu_percent": round(program["cpu"], 1)} if sort_by == "cpu" else {}),
            "memory_mb": round(program["memory"] / (1024 ** 2), 1),
            "pids": program["pids"][:5]
        }
        for program in ranked[:limit]
    ]


@mcp.tool(
    description="Retrieves NVIDIA GPU information including utilisation, memory and temperature.",
    annotations=READ_ONLY,
)
def get_gpu_info() -> dict:

    try:

        result = run_command(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.total,memory.used,temperature.gpu",
                "--format=csv,noheader,nounits"
            ],
            timeout=10
        )

    except ToolError:

        return {
            "error": "NVIDIA nvidia-smi utility not found"
        }

    if result.timed_out:

        return {
            "error": "GPU query timed out"
        }

    if result.exit_code != 0:

        return {
            "error": (result.stderr or result.stdout).strip()
        }

    gpus = []

    for row in csv.reader(io.StringIO(result.stdout)):

        if len(row) != 5:
            continue

        gpus.append({
            "name": row[0].strip(),
            "utilization_percent": _number(row[1]),
            "memory_total_mb": _number(row[2]),
            "memory_used_mb": _number(row[3]),
            "temperature_celsius": _number(row[4])
        })

    return {"gpus": gpus}


def _number(text: str) -> float | None:
    """nvidia-smi writes [N/A] for readings a card does not support."""
    try:
        return float(text)
    except ValueError:
        return None


if __name__ == "__main__":

    mcp.run()
