"""An assistant turn that ends with no text is retried once, so the user never gets a silent empty reply."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services import chat_service


def _chunk(content=None, finish=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=content, tool_calls=None), finish_reason=finish)]
    )


def _run(monkeypatch, streams):
    calls = []

    def fake_open_stream(client, **kwargs):
        calls.append(kwargs)
        return iter(streams[len(calls) - 1])

    monkeypatch.setattr(chat_service, "build_client", lambda: object())
    monkeypatch.setattr(chat_service, "groq_tool_definitions", lambda actor: [])
    monkeypatch.setattr(chat_service, "_open_stream", fake_open_stream)
    events = list(
        chat_service.stream_assistant_reply(MagicMock(), MagicMock(), [{"role": "user", "content": "How does ID, property and host verification work?"}])
    )
    return events, calls


def _final_text(events):
    done = [data for kind, data in events if kind == "done"][0]
    return "\n".join(b["text"] for b in done["blocks"] if b["type"] == "text")


def test_empty_reply_is_retried_without_tools(monkeypatch):
    events, calls = _run(monkeypatch, [[_chunk(finish="stop")], [_chunk("Verification has three steps."), _chunk(finish="stop")]])
    assert len(calls) == 2
    assert "tools" not in calls[1]
    assert _final_text(events) == "Verification has three steps."
    assert ("text", {"text": "Verification has three steps."}) in events


def test_normal_reply_is_not_retried(monkeypatch):
    events, calls = _run(monkeypatch, [[_chunk("All good."), _chunk(finish="stop")]])
    assert len(calls) == 1
    assert _final_text(events) == "All good."


def test_still_empty_after_retry_returns_no_text(monkeypatch):
    events, calls = _run(monkeypatch, [[_chunk(finish="stop")], [_chunk(finish="stop")]])
    assert len(calls) == 2
    assert _final_text(events) == ""
