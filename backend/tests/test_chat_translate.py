"""translate_texts: used to translate earlier chat messages when the language changes."""

import json
from types import SimpleNamespace

import pytest

from app.services import chat_service


def _completion(content: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture
def fake_llm(monkeypatch):
    calls = []

    def install(reply):
        monkeypatch.setattr(chat_service, "build_client", lambda: object())

        def fake_create(client, **kwargs):
            calls.append(kwargs)
            if isinstance(reply, Exception):
                raise reply
            return _completion(reply)

        monkeypatch.setattr(chat_service, "create_completion", fake_create)
        return calls

    return install


def test_translates_and_keeps_order(fake_llm):
    calls = fake_llm(json.dumps(["Bonjour", "Merci **beaucoup**"]))
    assert chat_service.translate_texts(["Hello", "Thanks **a lot**"], "FR") == ["Bonjour", "Merci **beaucoup**"]
    assert "French" in calls[0]["messages"][0]["content"]
    assert json.loads(calls[0]["messages"][1]["content"]) == ["Hello", "Thanks **a lot**"]


def test_accepts_code_fenced_json(fake_llm):
    fake_llm('```json\n["Hallo"]\n```')
    assert chat_service.translate_texts(["Hello"], "DE") == ["Hallo"]


@pytest.mark.parametrize("lang,name", [("EN", "English"), ("DE", "German"), ("ES", "Spanish"), ("PT", "Portuguese")])
def test_target_language_in_prompt(fake_llm, lang, name):
    calls = fake_llm(json.dumps(["x"]))
    chat_service.translate_texts(["y"], lang)
    assert name in calls[0]["messages"][0]["content"]


def test_empty_input_makes_no_call(fake_llm):
    calls = fake_llm("[]")
    assert chat_service.translate_texts([], "FR") == []
    assert calls == []


@pytest.mark.parametrize("bad", ["not json", json.dumps(["only one"]), json.dumps({"a": 1}), json.dumps([1, 2])])
def test_bad_model_output_is_an_error(fake_llm, bad):
    fake_llm(bad)
    with pytest.raises(chat_service.ChatServiceError):
        chat_service.translate_texts(["a", "b"], "FR")


def test_provider_failure_is_an_error(fake_llm):
    fake_llm(RuntimeError("boom"))
    with pytest.raises(chat_service.ChatServiceError):
        chat_service.translate_texts(["a"], "FR")


def test_unsupported_language(fake_llm):
    fake_llm("[]")
    with pytest.raises(chat_service.ChatServiceError):
        chat_service.translate_texts(["a"], "XX")
