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

    reset_index = next(
        i for i, event in enumerate(events) if event["event"] == "reset"
    )
    assert events[reset_index]["data"] == {"reason": "retry"}
    tokens_before = [
        e["data"]["text"]
        for e in events[:reset_index]
        if e["event"] == "token"
    ]
    tokens_after = [
        e["data"]["text"]
        for e in events[reset_index + 1 :]
        if e["event"] == "token"
    ]
    assert "".join(tokens_before) == "В апреле 1234.50 BYN."
    assert "".join(tokens_after) == "В апреле 372.49 BYN."

    done = [e for e in events if e["event"] == "done"]
    assert len(done) == 1
    assert done[0]["data"]["answer"] == "В апреле 372.49 BYN."
    assert done[0]["data"]["used_tools"] == ["get_monthly_totals"]
    assert len(ollama.seen) == 3
    assert ollama.seen[1][-1]["role"] == "user"
    assert "without calling any tool" in ollama.seen[1][-1]["content"]


def test_stream_emits_first_token_before_generation_finishes(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    async def scenario():
        release = asyncio.Event()

        async def chunks():
            yield _chunk("Привет")
            await release.wait()
            yield _chunk("!")

        class SlowOllama:
            async def chat(self, **kwargs):
                return chunks()

        stream = loop.run_agent_stream(
            SlowOllama(),
            FakeMcp(),
            "Привет",
            "model",
            1,
        )
        first = await asyncio.wait_for(anext(stream), timeout=0.2)
        release.set()
        rest = [event async for event in stream]
        return first, rest

    first, rest = asyncio.run(scenario())

    assert first == {
        "event": "token",
        "data": {"text": "Привет"},
    }
    assert [event["event"] for event in rest] == ["token", "done"]


def test_stream_merges_json_string_tool_call_fragments(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    ollama = FakeOllama([
        [
            _chunk(tool_calls=[_call("get_monthly_totals", '{"ye')]),
            _chunk(tool_calls=[_call("get_monthly_totals", 'ar": 2026}')]),
        ],
        [_chunk("ok")],
    ])
    mcp = FakeMcp()

    _collect(ollama, mcp)

    assert mcp.calls == [("get_monthly_totals", {"year": 2026})]


def test_stream_resets_text_if_tool_call_arrives_later(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    ollama = FakeOllama([
        [
            _chunk("Сейчас проверю"),
            _chunk(tool_calls=[_call("get_monthly_totals", {"year": 2026})]),
        ],
        [_chunk("Готово")],
    ])
    mcp = FakeMcp()

    events = _collect(ollama, mcp)
    resets = [e for e in events if e["event"] == "reset"]

    assert resets == [{"event": "reset", "data": {"reason": "tool_call"}}]
    final_tokens = [
        e["data"]["text"]
        for e in events[events.index(resets[0]) + 1 :]
        if e["event"] == "token"
    ]
    assert final_tokens == ["Готово"]


def test_run_agent_matches_stream_done(monkeypatch):
    monkeypatch.setattr(loop, "mcp_tools_to_ollama", lambda tools: [])

    def replies():
        return [
            [_chunk(tool_calls=[_call("get_monthly_totals", {"year": 2026})])],
            [_chunk("В марте 100 BYN")],
        ]

    events = _collect(FakeOllama(replies()), FakeMcp())
    done = [e for e in events if e["event"] == "done"][0]["data"]
    result = asyncio.run(
        loop.run_agent(
            FakeOllama(replies()),
            FakeMcp(),
            "Сколько я потратил в марте 2026?",
            "model",
            1,
        )
    )

    assert result.answer == done["answer"]
    assert result.used_tools == done["used_tools"]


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
