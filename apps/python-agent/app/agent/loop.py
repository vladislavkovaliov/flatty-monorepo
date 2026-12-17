import asyncio
import json
import re
from collections.abc import AsyncGenerator
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Protocol

from mcp import Client
from ollama import AsyncClient

from app.agent.mcp_client import build_server_params
from app.agent.ollama_client import build_ollama_client
from app.agent.tools import mcp_tools_to_ollama
from app.config import load_config

MAX_STEP = 6

TOOL_RETRY_PROMPT = (
    "You answered with numbers without calling any tool. "
    "Call get_monthly_totals for the asked period and "
    "answer only from its result."
)

SYSTEM_PROMT = (
    "You are a personal expenses assistant. For any numbers or facts, "
    "always call tools and never make up amounts. "
    "If there is no data, say so. Answer briefly and in Russian. "
    "If a list or table is requested, output only a Markdown table. "
    "For questions about spending amounts per month or year, call "
    "get_monthly_totals; get_year_months returns no amounts. "
    "Conversation history is context only: never reuse or extrapolate "
    "amounts from it, always call tools for the current question."
)


@dataclass
class AgentResult:
    answer: str
    used_tools: list[str] = field(default_factory=list)


class McpClient(Protocol):
    async def list_tools(self) -> Any: ...

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> Any: ...


def tool_result_to_text(result: Any) -> str:
    """CallToolResult -> string used to communicate with the model"""
    structured = getattr(result, "structured_content", None)

    if structured is not None:
        return json.dumps(
            structured,
            ensure_ascii=False,
            default=str,
        )

    parts: list[str] = []

    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)

        if text:
            parts.append(text)

    return "\n".join(parts)


def _arguments_to_dict(arguments: Any) -> dict[str, Any]:
    if arguments is None:
        return {}
    if isinstance(arguments, str):
        if not arguments.strip():
            return {}
        parsed: Any = json.loads(arguments)
        if not isinstance(parsed, dict):
            raise ValueError("tool arguments must be a JSON object")
        return {str(key): value for key, value in parsed.items()}
    return dict(arguments)


def _merge_tool_calls(
    accumulated: list[dict[str, Any]],
    incoming: Any,
) -> None:
    """Merge tool-call deltas into complete calls."""
    for call in incoming or []:
        name = call.function.name
        arguments = call.function.arguments

        if accumulated and accumulated[-1]["name"] == name:
            last = accumulated[-1]
            last_arguments = last["arguments"]

            if isinstance(last_arguments, str) or isinstance(arguments, str):
                previous = (
                    last_arguments
                    if isinstance(last_arguments, str)
                    else json.dumps(last_arguments or {}, ensure_ascii=False)
                )
                current = (
                    arguments
                    if isinstance(arguments, str)
                    else json.dumps(arguments or {}, ensure_ascii=False)
                )
                if previous in ("", "{}") and current not in ("", "{}"):
                    last["arguments"] = current
                elif current in ("", "{}") or previous == current:
                    last["arguments"] = previous
                else:
                    last["arguments"] = previous + current
                continue

            last_args = dict(last_arguments or {})
            args = dict(arguments or {})

            if args == last_args or not args:
                continue
            if not last_args:
                last_args.update(args)
                last["arguments"] = last_args
                continue
            if not (set(last_args) & set(args)):
                last_args.update(args)
                last["arguments"] = last_args
                continue
            if all(
                last_args[key] == args[key]
                for key in set(last_args) & set(args)
            ):
                last_args.update(args)
                last["arguments"] = last_args
                continue

        accumulated.append(
            {
                "name": name,
                "arguments": arguments if arguments is not None else {},
            }
        )


def _needs_tool_retry(used: list[str], retried: bool, answer: str) -> bool:
    return not used and not retried and re.search(r"\d", answer) is not None


async def run_agent_stream(
    ollama: AsyncClient,
    mcp: McpClient,
    question: str,
    model: str,
    resident_location_id: int,
    history: list[dict[str, Any]] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    tools_result = await mcp.list_tools()

    tools = mcp_tools_to_ollama(tools_result.tools)

    system_promt = (
        SYSTEM_PROMT + f"\nThe object (resident_location_id): {resident_location_id}"
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_promt},
    ]

    messages.extend(history or [])
    messages.append(
        {
            "role": "user",
            "content": question,
        }
    )

    used: list[str] = []
    retried = False

    for _ in range(MAX_STEP):
        tool_calls: list[dict[str, Any]] = []
        text = ""
        streamed_text = False

        stream = await ollama.chat(
            model=model,
            messages=messages,
            tools=tools,
            options={"temperature": 0.0},
            stream=True,
        )

        try:
            async for chunk in stream:
                msg = chunk.message

                if msg.tool_calls:
                    if not tool_calls and streamed_text:
                        yield {
                            "event": "reset",
                            "data": {"reason": "tool_call"},
                        }
                        streamed_text = False
                    _merge_tool_calls(tool_calls, msg.tool_calls)
                    continue

                if msg.content:
                    text = text + msg.content

                    if not tool_calls:
                        streamed_text = True
                        yield {
                            "event": "token",
                            "data": {"text": msg.content},
                        }
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()

        if not tool_calls:
            if _needs_tool_retry(used, retried, text):
                retried = True
                yield {
                    "event": "reset",
                    "data": {"reason": "retry"},
                }
                messages.append({"role": "assistant", "content": text})
                messages.append({"role": "user", "content": TOOL_RETRY_PROMPT})
                continue

            yield {
                "event": "done",
                "data": {
                    "answer": text,
                    "used_tools": used,
                },
            }
            return

        normalized_calls: list[dict[str, Any]] = []
        for call in tool_calls:
            arguments = call["arguments"]
            if isinstance(arguments, str):
                with suppress(TypeError, ValueError):
                    arguments = _arguments_to_dict(arguments)
            normalized_calls.append(
                {
                    "name": call["name"],
                    "arguments": arguments,
                }
            )
        tool_calls = normalized_calls

        messages.append(
            {
                "role": "assistant",
                "content": text,
                "tool_calls": [
                    {"function": call} for call in tool_calls
                ],
            }
        )

        for call in tool_calls:
            name = call["name"]

            used.append(name)

            yield {
                "event": "tool_start",
                "data": {
                    "name": name,
                },
            }

            try:
                arguments = _arguments_to_dict(call["arguments"])
                content = tool_result_to_text(
                    await mcp.call_tool(
                        name,
                        arguments=arguments,
                    )
                )
            except Exception as exc:
                content = f"Error calling tool {name}: {exc}"

            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": content,
                }
            )

    yield {
        "event": "done",
        "data": {
            "answer": "Not ready to get answer for MAX_STEP",
            "used_tools": used,
        },
    }


async def run_agent(
    ollama: AsyncClient,
    mcp: McpClient,
    question: str,
    model: str,
    resident_location_id: int,
    history: list[dict[str, Any]] | None = None,
) -> AgentResult:
    done: dict[str, Any] | None = None

    async for event in run_agent_stream(
        ollama,
        mcp,
        question,
        model,
        resident_location_id,
        history=history,
    ):
        if event["event"] == "done":
            done = event["data"]

    if done is None:
        raise RuntimeError("agent stream finished without done event")

    used_tools = done.get("used_tools", [])
    if not isinstance(used_tools, list):
        used_tools = []

    answer = done.get("answer", "")
    return AgentResult(
        answer=answer if isinstance(answer, str) else str(answer),
        used_tools=[str(name) for name in used_tools],
    )


async def main() -> None:
    cfg = load_config()

    ollama = build_ollama_client(cfg)

    async with Client(build_server_params(cfg.database_url)) as mcp:
        result = await run_agent(
            ollama=ollama,
            mcp=mcp,
            question="Сколько всего я потратил в июне 2026 года?",
            model=cfg.ollama,
            resident_location_id=1,
        )

    print("Answer:", result.answer)
    print("Used tools:", result.used_tools)


if __name__ == "__main__":
    asyncio.run(main())
