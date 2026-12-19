import json

from fastapi.testclient import TestClient

import app.api.app as app_module


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in body.split("\n\n"):
        if not frame.strip() or frame.startswith(":"):
            continue
        event = ""
        data = None
        for line in frame.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        if event:
            events.append((event, data or {}))
    return events


def _install_fake_state(monkeypatch) -> None:
    monkeypatch.setattr(
        app_module.app.state,
        "ollama",
        object(),
        raising=False,
    )
    monkeypatch.setattr(
        app_module.app.state,
        "mcp",
        object(),
        raising=False,
    )
    monkeypatch.setattr(
        app_module.app.state,
        "model",
        "model",
        raising=False,
    )


def test_chat_stream_returns_sse_events(monkeypatch):
    _install_fake_state(monkeypatch)

    def fake_run_agent_stream(*args, **kwargs):
        async def stream():
            yield {"event": "token", "data": {"text": "Привет"}}
            yield {
                "event": "tool_start",
                "data": {"name": "get_monthly_totals"},
            }
            yield {
                "event": "done",
                "data": {
                    "answer": "Привет",
                    "used_tools": ["get_monthly_totals"],
                },
            }

        return stream()

    monkeypatch.setattr(
        app_module,
        "run_agent_stream",
        fake_run_agent_stream,
    )

    client = TestClient(app_module.app)
    with client.stream(
        "POST",
        "/chat/stream",
        json={"message": "привет"},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "text/event-stream"
        )
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-accel-buffering"] == "no"
        body = response.read().decode()

    events = _parse_sse(body)
    assert [event for event, _ in events] == [
        "token",
        "tool_start",
        "done",
    ]
    assert events[0][1] == {"text": "Привет"}
    assert events[2][1] == {
        "answer": "Привет",
        "used_tools": ["get_monthly_totals"],
    }


def test_chat_stream_sends_error_event_after_start(monkeypatch):
    _install_fake_state(monkeypatch)

    def fake_run_agent_stream(*args, **kwargs):
        async def stream():
            yield {"event": "token", "data": {"text": "часть"}}
            raise RuntimeError("boom")

        return stream()

    monkeypatch.setattr(
        app_module,
        "run_agent_stream",
        fake_run_agent_stream,
    )

    client = TestClient(app_module.app)
    with client.stream(
        "POST",
        "/chat/stream",
        json={"message": "привет"},
    ) as response:
        assert response.status_code == 200
        body = response.read().decode()

    events = _parse_sse(body)
    assert events[0] == ("token", {"text": "часть"})
    assert events[-1] == ("error", {"detail": "boom"})
