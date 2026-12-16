import asyncio
from types import SimpleNamespace

from app.agent import loop


def _chunk(content="", tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def _call(name, arguments=None):
    return SimpleNamespace(
        function=SimpleNamespace(name=name, arguments=arguments or {})
    )


async def _stream(*chunks):
    for chunk in chunks:
        yield chunk


class FakeOllama:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    async def chat(self, **kwargs):
        self.seen.append(list(kwargs["messages"]))
        return _stream(*self.replies.pop(0))


class FakeMcp:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return SimpleNamespace(tools=[])

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments))
        return SimpleNamespace(structured_content={"total": 100.0}, content=[])


def _collect(ollama, mcp, question="Сколько я потратил в марте 2026?",
             history=None):
    async def collect():
        return [
            event
            async for event in loop.run_agent_stream(
                ollama,
                mcp,
                question,
                "model",
                1,
                history=history,
            )
        ]

    return asyncio.run(collect())


def test_stream_emits_single_done_after_tools(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    ollama = FakeOllama([
        [_chunk(tool_calls=[_call("get_monthly_totals", {"year": 2026})])],
        [_chunk("В "), _chunk("марте 100 BYN")],
    ])
    mcp = FakeMcp()

    events = _collect(ollama, mcp)
    done_events = [e for e in events if e["event"] == "done"]

    assert len(done_events) == 1
    assert done_events[0]["data"] == {
        "answer": "В марте 100 BYN",
        "used_tools": ["get_monthly_totals"],
    }
    assert events[0] == {
        "event": "tool_start",
        "data": {"name": "get_monthly_totals"},
    }
    tokens = [e["data"]["text"] for e in events if e["event"] == "token"]
    assert tokens == ["В ", "марте 100 BYN"]
    assert mcp.calls == [("get_monthly_totals", {"year": 2026})]


def test_stream_merges_fragmented_tool_call_chunks(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    ollama = FakeOllama([
        [
            _chunk(tool_calls=[_call("get_monthly_totals", {})]),
            _chunk(tool_calls=[_call("get_monthly_totals", {"year": 2026})]),
        ],
        [_chunk("ok")],
    ])
    mcp = FakeMcp()

    events = _collect(ollama, mcp)

    tool_starts = [e for e in events if e["event"] == "tool_start"]
    assert len(tool_starts) == 1
    assert mcp.calls == [("get_monthly_totals", {"year": 2026})]


def test_stream_retries_numeric_answer_without_tool(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    ollama = FakeOllama([
        [_chunk("В апреле "), _chunk("1234.50 BYN.")],
        [_chunk(tool_calls=[_call("get_monthly_totals", {"month": 4})])],
        [_chunk("В апреле 372.49 BYN.")],
    ])
    mcp = FakeMcp()

    events = _collect(
        ollama,
        mcp,
        question="а в апреле?",
        history=[
            {"role": "user", "content": "Сколько я потратил в марте 2026?"},
            {"role": "assistant", "content": "В марте 2026 вы потратили 100 BYN."},
        ],
    )

    tokens = [e["data"]["text"] for e in events if e["event"] == "token"]
    assert "".join(tokens) == "В апреле 372.49 BYN."
    assert all("1234" not in token for token in tokens)

    done = [e for e in events if e["event"] == "done"]
    assert len(done) == 1
    assert done[0]["data"]["answer"] == "В апреле 372.49 BYN."
    assert done[0]["data"]["used_tools"] == ["get_monthly_totals"]
    assert len(ollama.seen) == 3
    assert ollama.seen[1][-1]["role"] == "user"
    assert "without calling any tool" in ollama.seen[1][-1]["content"]


def test_stream_passes_history_between_system_and_question(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    history = [
        {"role": "user", "content": "Сколько в марте?"},
        {"role": "assistant", "content": "100 BYN."},
    ]
    ollama = FakeOllama([[_chunk("ok")]])
    mcp = FakeMcp()

    _collect(ollama, mcp, question="а в апреле?", history=history)

    messages = ollama.seen[0]
    assert messages[0]["role"] == "system"
    assert messages[1:3] == history
    assert messages[-1] == {"role": "user", "content": "а в апреле?"}
