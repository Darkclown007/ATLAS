# Adding an MCP server

ATLAS works with any MCP server. It finds the server's tools by itself.

## Use an existing server

Open **Servers**, press **Add server...**, and enter the command that starts it or its
URL. ATLAS runs the command on your computer, so add only servers you trust. ATLAS
asks for approval each time one of its tools is used.

## Write your own

1. Create `app/servers/weather/__init__.py` (empty) and `app/servers/weather/server.py`:

   ```python
   from mcp.server import MCPServer
   from mcp.server.mcpserver.exceptions import ToolError

   from app.servers.common import READ_ONLY

   mcp = MCPServer("ATLAS Weather")


   @mcp.tool(
       description="Converts a temperature from Celsius to Fahrenheit.",
       annotations=READ_ONLY,
   )
   def convert_temperature(celsius: float) -> dict:

       if celsius < -273.15:
           raise ToolError("That is below absolute zero.")

       return {"fahrenheit": celsius * 9 / 5 + 32}


   if __name__ == "__main__":
       mcp.run()
   ```

2. Add it to the list in `config/servers.json`:

   ```json
   {
     "name": "weather",
     "description": "Temperature conversion",
     "module": "app.servers.weather.server",
     "enabled": true,
     "trusted": true,
     "keywords": ["temperature", "celsius", "fahrenheit", "weather"]
   }
   ```

3. Restart ATLAS. The new tool appears on the Servers page. The standalone app gets it
   after you [install it again](standalone-app.md).

### Advice

- **Write the description for the model.** It is all the model has to choose by. Say
  what the tool does and what each argument means.
- **Use a tool name no other server uses.** Duplicates are refused.
- **Mark tools honestly.** `READ_ONLY` tools run without asking. Use `NEEDS_APPROVAL`
  for anything that runs code, or changes or sends something.
- **Raise `ToolError` for problems you expect.** Its message reaches the model. Any
  other exception shows only a general error, and the details go to
  `logs/servers.log`.
- **Use `resolve_path` for every path and `run_command` for every program.** Both are in
  `app/servers/common.py`. A program started another way can swallow the server's
  input and make it hang.
- **Never `print` in a server.** Standard output carries the MCP messages.

## Fields in servers.json

| Field | Meaning |
|---|---|
| `name` | A unique name |
| `module`, `command` or `url` | Exactly one: a Python module in this project, a program, or an address |
| `args`, `env`, `cwd` | Arguments, extra environment variables and starting folder |
| `description` | Shown on the Servers page |
| `enabled` | Whether ATLAS connects to it |
| `trusted` | Whether its read-only tools may run without asking |
| `keywords` | Words in a question that suggest this server |
