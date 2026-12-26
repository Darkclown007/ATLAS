import asyncio
import sys
import json

from pathlib import Path
from mcp import Client, StdioServerParameters



# Locate the ATLAS project directory
PROJECT_ROOT = Path(__file__).resolve().parents[2]


# Configure the MCP server process
server_parameters = StdioServerParameters(
    command=sys.executable,
    args=[
        "-m",
        "app.servers.system.server"
    ],
    cwd=str(PROJECT_ROOT)
)

def extract_result(result):

    if result.is_error:
        raise RuntimeError("MCP tool execution failed")

    for item in result.content:

        if hasattr(item, "text"):

            return json.loads(item.text)

    return None

async def main():

    print("\n========== ATLAS MCP CLIENT ==========\n")

    # Establish connection with MCP server
    async with Client(server_parameters) as client:

        print("Connected to ATLAS System Intelligence Server.")

        # -----------------------------------
        # DISCOVER AVAILABLE TOOLS
        # -----------------------------------

        tools_result = await client.list_tools()

        print("\nAVAILABLE MCP TOOLS:\n")

        for tool in tools_result.tools:
            print(f"Tool: {tool.name}")
            print(f"Description: {tool.description}")
            print(f"Input Schema: {tool.input_schema}")

            print("-" * 50)

        # -----------------------------------
        # EXECUTE CPU MONITORING TOOL
        # -----------------------------------

        print("\nEXECUTING CPU MONITORING TOOL...\n")

        cpu_result = await client.call_tool(
            "get_cpu_usage",
            {}
        )

        print("CPU RESULT:")

        cpu_data = extract_result(cpu_result)

        print(json.dumps(cpu_data, indent=4))

        # -----------------------------------
        # EXECUTE MEMORY MONITORING TOOL
        # -----------------------------------

        print("\nEXECUTING MEMORY MONITORING TOOL...\n")

        memory_result = await client.call_tool(
            "get_memory_usage",
            {}
        )

        print("MEMORY RESULT:")

        memory_data = extract_result(memory_result)

        print(json.dumps(memory_data, indent=4))

        print("\n========== TEST COMPLETE ==========\n")


if __name__ == "__main__":

    asyncio.run(main())