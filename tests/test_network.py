import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.network import server as network

WINDOWS_PING = """
Pinging 1.1.1.1 with 32 bytes of data:
Reply from 1.1.1.1: bytes=32 time=12ms TTL=58
Reply from 1.1.1.1: bytes=32 time<1ms TTL=58
Request timed out.
Reply from 192.168.1.24: Destination host unreachable.

    Minimum = 1ms, Maximum = 12ms, Average = 6ms
"""


def test_only_real_replies_count():
    assert network._ping_times(WINDOWS_PING) == [12.0, 1.0]


@pytest.mark.parametrize("host", ["-t", "", "a b", "host;whoami", "host&calc", "-n 5"])
def test_ping_refuses_anything_but_a_host(host):
    with pytest.raises(ToolError):
        network.ping_host(host)


def test_ping_this_computer():
    result = network.ping_host("127.0.0.1", count=1)

    assert result["reachable"]
    assert result["packet_loss_percent"] == 0


def test_interfaces_and_statistics():
    assert network.get_network_interfaces()
    assert network.get_network_statistics()


def test_ip_configuration():
    configuration = network.get_ip_configuration()

    assert configuration["hostname"]
    assert isinstance(configuration["adapters"], list)


def test_connection_list_respects_the_limit():
    connections = network.get_active_connections(limit=3, include_listening=True)

    assert connections["shown"] == len(connections["connections"]) <= 3


@pytest.mark.parametrize("port, timeout", [(0, 1), (70000, 1), (80, 0), (80, 60)])
def test_connectivity_arguments_are_checked(port, timeout):
    with pytest.raises(ToolError):
        network.check_tcp_connectivity("127.0.0.1", port, timeout)


@pytest.mark.parametrize(
    "reachable, dns, connected, phrase",
    [
        (True, True, True, "working"),
        (True, False, True, "DNS"),
        (False, True, False, "firewall"),
        (False, False, False, "no internet"),
    ],
)
def test_internet_conclusions(monkeypatch, reachable, dns, connected, phrase):
    monkeypatch.setattr(network, "check_tcp_connectivity", lambda host, port: {
        "host": host, "port": port, "reachable": reachable, "latency_ms": 5
    })
    monkeypatch.setattr(network, "resolve_hostname", lambda name: {
        "addresses": ["192.0.2.1"] if dns else []
    })
    result = network.check_internet_connection()

    assert result["connected"] is connected
    assert phrase in result["conclusion"]
