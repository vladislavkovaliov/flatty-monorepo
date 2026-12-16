import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_server_params(database_url: str | None = None) -> StdioServerParameters:
    """Parameters running MCP-server as subprocess via stdio"""
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(PROJECT_ROOT),
        env={"DATABASE_URL": database_url} if database_url is not None else None,
    )

async def main() -> None:
    async with Client(build_server_params()) as client:
        tools = await client.list_tools()
        for t in tools.tools:
            print(t.name)

        result = await client.call_tool(
            "get_monthly_totals",
            {"resident_location_id": 1},
        )
        print(result.is_error)
        if result.content:
            for block in result.content:
                print(getattr(block, "text", block))
        else:
            print(result.structured_content)


if __name__ == "__main__":
    asyncio.run(main())