from mcp.types import Tool

from app.agent.tools import mcp_tools_to_ollama


def test_mcp_tools_to_ollama_maps_schema() -> None:
    schema = {
        "type": "object",
        "properties": {
            "resident_location_id": {"type": "integer"},
        },
        "required": ["resident_location_id"],
    }
    tools = [
        Tool(
            name="get_monthly_totals",
            description="Return monthly spending totals.",
            inputSchema=schema,
        )
    ]

    converted = mcp_tools_to_ollama(tools)

    assert converted == [
        {
            "type": "function",
            "function": {
                "name": "get_monthly_totals",
                "description": "Return monthly spending totals.",
                "parameters": schema,
            },
        }
    ]


def test_mcp_tools_to_ollama_falls_back_to_empty_object_schema() -> None:
    tool = Tool(name="list_categories", description=None, inputSchema={})

    converted = mcp_tools_to_ollama([tool])

    assert converted == [
        {
            "type": "function",
            "function": {
                "name": "list_categories",
                "description": None,
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
