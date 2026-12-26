import asyncio
import sys
from pathlib import Path

from app.core.mcp_manager import MCPManager


async def main():

    manager = MCPManager()

    project_root = Path(__file__).resolve().parents[1]

    system_server = project_root / "app" / "servers" / "system" / "server.py"

    try:

        print("\n========== ATLAS MCP MANAGER ==========\n")

        await manager.connect_server(
            name="system",
            command=sys.executable,
            args=[str(system_server)]
        )

        manager.print_tools()

        print("\n========== TESTING TOOL EXECUTION ==========\n")

        cpu_result = await manager.execute_tool(
            "get_cpu_usage"
        )

        for item in cpu_result.content:
            if hasattr(item, "text"):
                print(item.text)

        memory_result = await manager.execute_tool(
            "get_memory_usage"
        )

        for item in memory_result.content:
            if hasattr(item, "text"):
                print(item.text)

    finally:

        await manager.disconnect_all()


if __name__ == "__main__":
    asyncio.run(main())