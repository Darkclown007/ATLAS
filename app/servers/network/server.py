import ipaddress
import json
import re
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import psutil

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import READ_ONLY, run_command


mcp = MCPServer("ATLAS Network Intelligence")


@mcp.tool(
    description="Retrieves available network interfaces and their IP addresses.",
    annotations=READ_ONLY,
)
def get_network_interfaces() -> dict:

    interfaces = psutil.net_if_addrs()
    interface_stats = psutil.net_if_stats()

    result = {}

    for interface, addresses in interfaces.items():

        stats = interface_stats.get(interface)

        result[interface] = {
            "is_up": stats.isup if stats else None,
            "speed_mbps": stats.speed if stats else None,
            "addresses": []
        }

        for address in addresses:

            if address.family == socket.AF_INET:
                address_type = "IPv4"

            elif address.family == socket.AF_INET6:
                address_type = "IPv6"

            else:
                continue

            result[interface]["addresses"].append({
                "type": address_type,
                "address": address.address,
                "netmask": address.netmask
            })

    return result


@mcp.tool(
    description="Retrieves the local IP address of this computer.",
    annotations=READ_ONLY,
)
def get_local_ip() -> dict:

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    try:
        # UDP connect selects a route without sending application data.
        sock.connect(("192.0.2.1", 80))

        local_ip = sock.getsockname()[0]

        return {
            "local_ip": local_ip
        }

    except OSError as error:

        return {
            "local_ip": None,
            "error": str(error)
        }

    finally:
        sock.close()


@mcp.tool(
    description="Retrieves network traffic statistics: data sent and received by each interface since startup.",
    annotations=READ_ONLY,
)
def get_network_statistics() -> dict:

    counters = psutil.net_io_counters(pernic=True)

    result = {}

    for interface, data in counters.items():

        result[interface] = {
            "bytes_sent": data.bytes_sent,
            "bytes_received": data.bytes_recv,
            "packets_sent": data.packets_sent,
            "packets_received": data.packets_recv,
            "errors_in": data.errin,
            "errors_out": data.errout,
            "dropped_in": data.dropin,
            "dropped_out": data.dropout
        }

    return result


@mcp.tool(
    description="Resolves a hostname into its corresponding IP addresses.",
    annotations=READ_ONLY,
)
def resolve_hostname(hostname: str) -> dict:

    try:

        addresses = socket.getaddrinfo(
            hostname,
            None
        )

        unique_addresses = list(set(
            address[4][0] for address in addresses
        ))

        return {
            "hostname": hostname,
            "addresses": unique_addresses
        }

    except (socket.gaierror, UnicodeError) as error:

        return {
            "hostname": hostname,
            "addresses": [],
            "error": str(error)
        }


@mcp.tool(
    description="Tests TCP connectivity to a specified host and port.",
    annotations=READ_ONLY,
)
def check_tcp_connectivity(
    host: str,
    port: int,
    timeout: float = 3.0
) -> dict:

    if not 1 <= port <= 65535:
        raise ToolError("Port must be between 1 and 65535.")

    if not 0 < timeout <= 10:
        raise ToolError("Timeout must be greater than 0 and at most 10 seconds.")

    start_time = time.perf_counter()

    try:

        with socket.create_connection(
            (host, port),
            timeout=timeout
        ):

            latency = (time.perf_counter() - start_time) * 1000

            return {
                "host": host,
                "port": port,
                "reachable": True,
                "latency_ms": round(latency, 2)
            }

    except OSError as error:

        return {
            "host": host,
            "port": port,
            "reachable": False,
            "error": str(error)
        }


# Well-known public addresses. Using numbers rather than names lets the check
# tell "no internet" apart from "internet works but DNS does not".
INTERNET_ENDPOINTS = [("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443)]
DNS_TEST_NAME = "example.com"


@mcp.tool(
    description="Checks whether this computer has a working internet connection, including DNS.",
    annotations=READ_ONLY,
)
def check_internet_connection() -> dict:

    with ThreadPoolExecutor() as pool:

        dns = pool.submit(resolve_hostname, DNS_TEST_NAME)
        checks = list(pool.map(
            lambda endpoint: check_tcp_connectivity(*endpoint),
            INTERNET_ENDPOINTS
        ))
        dns_working = bool(dns.result()["addresses"])

    latencies = [check["latency_ms"] for check in checks if check["reachable"]]
    connected = bool(latencies)

    if connected and dns_working:
        conclusion = "The internet connection is working."
    elif connected:
        conclusion = "The internet is reachable, but DNS name lookup is failing."
    elif dns_working:
        conclusion = (
            "Names resolve, but public servers cannot be reached. "
            "A firewall, proxy or sign-in page may be blocking traffic."
        )
    else:
        conclusion = "There is no internet connection."

    return {
        "connected": connected,
        "dns_working": dns_working,
        "latency_ms": min(latencies) if latencies else None,
        "conclusion": conclusion,
        "checks": checks
    }


@mcp.tool(
    description="Pings a host name or IP address and reports packet loss and round-trip times.",
    annotations=READ_ONLY,
)
def ping_host(host: str, count: int = 4) -> dict:

    host = _valid_host(host)
    count = max(1, min(count, 10))

    if sys.platform == "win32":
        command = ["ping", "-n", str(count), "-w", "2000", host]
    else:
        command = ["ping", "-c", str(count), "-W", "2", host]

    result = run_command(command, timeout=count * 3 + 10)
    times = _ping_times(result.stdout)

    if not times and result.exit_code != 0 and "%" not in result.stdout:

        return {
            "host": host,
            "reachable": False,
            "error": (result.stdout or result.stderr).strip() or "Ping failed"
        }

    return {
        "host": host,
        "reachable": bool(times),
        "sent": count,
        "received": len(times),
        "packet_loss_percent": round(100 * (count - len(times)) / count, 1),
        "average_ms": round(sum(times) / len(times), 1) if times else None,
        "minimum_ms": min(times, default=None),
        "maximum_ms": max(times, default=None)
    }


def _valid_host(host: str) -> str:
    """Accept only real host names and addresses, never command options."""
    host = host.strip()

    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass

    if len(host) <= 253 and re.fullmatch(
        r"[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?"
        r"(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*\.?",
        host
    ):
        return host

    raise ToolError(f"Not a valid host name or IP address: {host!r}")


def _ping_times(output: str) -> list[float]:
    """Round-trip times from the reply lines, in any display language.

    The summary line also holds times, but separates them with commas or
    slashes; "Destination unreachable" replies hold no time at all.
    """
    times = []

    for line in output.splitlines():

        match = re.search(r"[=<]\s*(\d+(?:\.\d+)?)\s*ms", line)

        if match and "," not in line and "/" not in line:
            times.append(float(match.group(1)))

    return times


@mcp.tool(
    description="Retrieves active network connections and the programs that own them.",
    annotations=READ_ONLY,
)
def get_active_connections(limit: int = 30, include_listening: bool = False) -> dict:

    try:
        connections = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        raise ToolError(
            "Listing connections needs administrator rights on this system."
        ) from None

    wanted = {psutil.CONN_ESTABLISHED}

    if include_listening:
        wanted.add(psutil.CONN_LISTEN)

    selected = [c for c in connections if c.status in wanted]
    names = {}
    limit = max(1, min(limit, 200))
    result = []

    for connection in selected[:limit]:

        if connection.pid not in names:

            try:
                names[connection.pid] = psutil.Process(connection.pid).name()
            except (psutil.Error, TypeError, ValueError):
                names[connection.pid] = None

        result.append({
            "program": names[connection.pid],
            "pid": connection.pid,
            "local": _endpoint(connection.laddr),
            "remote": _endpoint(connection.raddr),
            "status": connection.status
        })

    return {
        "total": len(selected),
        "shown": len(result),
        "connections": result
    }


def _endpoint(address) -> str | None:
    return f"{address.ip}:{address.port}" if address else None


@mcp.tool(
    description="Retrieves the IP configuration: addresses, default gateway and DNS servers of each active connection.",
    annotations=READ_ONLY,
)
def get_ip_configuration() -> dict:

    return {
        "hostname": socket.gethostname(),
        "local_ip": get_local_ip()["local_ip"],
        "adapters": _adapters()
    }


@mcp.tool(
    description="Retrieves the configured DNS servers and tests whether a name resolves, with timing.",
    annotations=READ_ONLY,
)
def get_dns_information(test_name: str = DNS_TEST_NAME) -> dict:

    servers = {
        adapter["name"]: adapter["dns_servers"]
        for adapter in _adapters() if adapter["dns_servers"]
    }

    start_time = time.perf_counter()
    lookup = resolve_hostname(test_name)
    lookup["lookup_ms"] = round((time.perf_counter() - start_time) * 1000, 2)

    return {
        "dns_servers": servers,
        "test_lookup": lookup
    }


# Asking Windows for JSON avoids parsing ipconfig, whose text is translated.
_ADAPTER_SCRIPT = """
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$items = Get-CimInstance Win32_NetworkAdapterConfiguration -Filter IPEnabled=TRUE |
  Select-Object Description, IPAddress, DefaultIPGateway, DNSServerSearchOrder, DHCPEnabled
ConvertTo-Json -InputObject @($items) -Depth 3 -Compress
"""


def _adapters() -> list[dict]:

    if sys.platform != "win32":
        return _adapters_from_psutil()

    result = run_command(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _ADAPTER_SCRIPT],
        timeout=30
    )

    try:
        items = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise ToolError(
            "Windows did not return its network configuration: "
            + (result.stderr.strip()[:300] or "no output")
        ) from None

    # Windows knows the hardware name; psutil knows the name people see, such
    # as "WiFi". The address links the two.
    friendly = {
        address["address"]: name
        for name, item in get_network_interfaces().items()
        for address in item["addresses"]
    }
    adapters = []

    for item in items:

        addresses = item["IPAddress"] or []

        adapters.append({
            "name": next(
                (friendly[a] for a in addresses if a in friendly),
                item["Description"]
            ),
            "description": item["Description"],
            "ipv4": [a for a in addresses if ":" not in a],
            "ipv6": [a for a in addresses if ":" in a],
            "gateway": item["DefaultIPGateway"] or [],
            "dns_servers": item["DNSServerSearchOrder"] or [],
            "dhcp": item["DHCPEnabled"]
        })

    return adapters


def _adapters_from_psutil() -> list[dict]:
    """Linux and macOS: addresses from psutil, DNS from resolv.conf."""
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as file:
            dns = [
                line.split()[1] for line in file
                if line.startswith("nameserver") and len(line.split()) > 1
            ]
    except OSError:
        dns = []

    return [
        {
            "name": name,
            "ipv4": [a["address"] for a in item["addresses"] if a["type"] == "IPv4"],
            "ipv6": [a["address"] for a in item["addresses"] if a["type"] == "IPv6"],
            "gateway": [],
            "dns_servers": dns
        }
        for name, item in get_network_interfaces().items() if item["is_up"]
    ]


if __name__ == "__main__":
    mcp.run()