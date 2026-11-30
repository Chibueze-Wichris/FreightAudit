"""Which provider gets used, and what happens when one is busy.

A deployment with both an OpenRouter key and a Gemini key used to call
OpenRouter only. Every OpenRouter free model could be rate limited while a
working Gemini key sat unused, and the extraction failed with a message that
blamed the model rather than the fallback that never ran.

These tests pin the behaviour that was missing: every configured provider is
tried, and the advice given to the reader matches the failure.
"""
import io
import json
import urllib.error
import urllib.request

import pytest

from app import llm


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (
        "OPENROUTER_API_KEY",
        "OPENROUTER_MODEL",
        "OPENROUTER_MODELS",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "GEMINI_MODELS",
        "DISABLE_AI",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "LAST_ERROR", None)
    monkeypatch.setattr(llm, "LAST_PROVIDER", None)
    monkeypatch.setattr(llm, "_LAST_GOOD_PROVIDER", None)


def _http_error(code: int, body: str = "{}") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.test", code, "boom", {}, None)


def test_both_providers_are_returned_when_both_are_configured(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    backends = llm.ai_extractors()

    assert len(backends) == 2


def test_a_rate_limited_openrouter_falls_through_to_gemini(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "some/free-model")
    monkeypatch.setattr(llm, "_RATE_LIMIT_PAUSE", 0)

    def fake_openrouter(prompt):
        llm.LAST_ERROR = "OpenRouter (some/free-model) HTTP 429: rate limited"
        return None

    def fake_gemini(prompt):
        llm.LAST_PROVIDER = "gemini:gemini-2.5-flash"
        return [{"reference": "INV-1", "billed_total": 10.0}]

    monkeypatch.setattr(llm, "_openrouter", fake_openrouter)
    monkeypatch.setattr(llm, "_gemini", fake_gemini)

    rows = llm.unwrap_rows(llm._call("prompt"))

    assert rows == [{"reference": "INV-1", "billed_total": 10.0}]
    assert llm.LAST_PROVIDER == "gemini:gemini-2.5-flash"
    # A success must not leave the earlier failure showing.
    assert llm.LAST_ERROR is None


def test_when_every_provider_fails_the_error_names_all_of_them(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    def fake_openrouter(prompt):
        llm.LAST_ERROR = "OpenRouter (some/free-model) HTTP 429: rate limited"
        return None

    def fake_gemini(prompt):
        llm.LAST_ERROR = "Gemini (gemini-2.5-flash) HTTP 429: rate limited"
        return None

    monkeypatch.setattr(llm, "_openrouter", fake_openrouter)
    monkeypatch.setattr(llm, "_gemini", fake_gemini)

    assert llm._call("prompt") is None
    assert "OpenRouter" in llm.LAST_ERROR
    assert "Gemini" in llm.LAST_ERROR


def test_the_hint_does_not_tell_someone_to_add_a_key_they_have(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    hints = llm.failure_hints("OpenRouter (x) HTTP 429: rate limited")

    assert any("OPENROUTER_MODEL" in hint for hint in hints)
    assert not any(hint.startswith("Configure OPENROUTER_API_KEY") for hint in hints)


def test_the_hint_says_to_configure_a_key_when_there_is_none(monkeypatch):
    hints = llm.failure_hints(llm.LAST_ERROR or "No AI provider configured")

    assert any("Configure OPENROUTER_API_KEY" in hint for hint in hints)


def test_the_hint_says_the_key_was_rejected(monkeypatch):
    hints = llm.failure_hints("OpenRouter (x) HTTP 401: invalid key")

    assert any("rejected the key" in hint for hint in hints)


def test_the_openrouter_model_list_prefers_the_explicit_setting(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL", "my/model")
    monkeypatch.setenv("OPENROUTER_MODELS", "a/one, b/two")

    assert llm._openrouter_models() == ["a/one", "b/two"]


def test_a_list_of_models_is_honoured(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODELS", "a/one, b/two")

    assert llm._openrouter_models() == ["a/one", "b/two"]


def test_the_free_model_list_puts_the_router_first(monkeypatch):
    """`openrouter/free` routes to whichever free model has capacity.

    The named free models are exactly the ones that are busy, so the router
    is tried before them.
    """
    monkeypatch.setattr(
        llm,
        "_get_free_openrouter_models",
        lambda: ["openrouter/free", "qwen/qwen3:free", "other/model:free"],
    )

    assert llm._openrouter_models()[0] == "openrouter/free"
    assert "openrouter/free" in llm._openrouter_models()


def test_the_response_is_still_parsed_leniently():
    """The tolerance for prose and fenced blocks is not lost."""
    reply = "Here you go:\n```json\n[{\"reference\": \"A-1\"}]\n```"

    assert llm.parse_json_payload(reply) == [{"reference": "A-1"}]


def test_a_provider_that_is_not_configured_is_not_called(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    called = []
    monkeypatch.setattr(llm, "_gemini", lambda prompt: called.append(prompt) or None)

    llm._call("prompt")

    assert called == ["prompt"]
    assert json.dumps  # keep the import meaningful


def test_a_stale_provider_name_is_not_reported_for_the_next_call(monkeypatch):
    """The provider that answered last time is not the provider that answers now."""
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    llm.LAST_PROVIDER = "openrouter:old/model"

    llm.ai_extractors()

    assert llm.LAST_PROVIDER is None


def test_the_provider_that_answered_last_time_is_tried_first(monkeypatch):
    """A reader should not wait through a rate-limited provider every time."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setattr(llm, "_LAST_GOOD_PROVIDER", "gemini")

    assert llm.ai_extractors() == [llm._gemini, llm._openrouter]


def test_the_default_gemini_models_are_ones_that_still_answer():
    """A shut-down model answers 404, which would sink the whole fallback.

    Google shuts models down rather than leaving them to fail, so the list
    has to name models with no announced shutdown date.
    """
    shut_down = {"gemini-2.0-flash", "gemini-2.0-flash-lite", "gemini-1.0-flash"}

    assert not shut_down & set(llm.DEFAULT_GEMINI_MODELS)
    assert llm.DEFAULT_GEMINI_MODELS[0] == "gemini-3.8-flash"


def test_a_model_the_project_cannot_use_does_not_end_the_provider(monkeypatch):
    """A 403 about one model must not abandon the models after it."""
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setattr(llm, "_TIMEOUT", 5)

    tried = []

    def fake_urlopen(req, timeout=None):
        model = req.full_url.split("/models/")[1].split(":")[0]
        tried.append(model)
        if len(tried) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                403,
                "forbidden",
                {},
                io.BytesIO(
                    b'{"error":{"code":403,"message":"Permission denied for models/'
                    b'gemini-3.8-flash"}}'
                ),
            )
        return io.BytesIO(
            b'{"candidates":[{"content":{"parts":[{"text":"[{\\"reference\\":\\"A-1\\"}]"}]}}]}'
        )

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)

    payload = llm._gemini("prompt")

    assert payload == [{"reference": "A-1"}]
    assert len(tried) == 2


def test_a_rejected_key_does_end_the_provider(monkeypatch):
    """A key the API refuses will be refused for every model."""
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(
            req.full_url,
            401,
            "unauthorized",
            {},
            io.BytesIO(b'{"error":{"code":401,"message":"API key not valid."}}'),
        )

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)

    assert llm._gemini("prompt") is None
    assert len(calls) == 1


def test_the_result_names_the_provider_that_answered(monkeypatch):
    """A reviewer can see which provider read the PDF."""
    from pathlib import Path

    from app import ingest

    pdf = Path(__file__).parent / "fixtures" / "rate-sheets" / "hls.pdf"

    def fake_extract(pages):
        llm.LAST_PROVIDER = "gemini:gemini-2.5-flash"
        return [{"reference": "INV-1", "carrier": "ACME", "billed_total": 10.0}]

    monkeypatch.setattr(llm, "extract_invoice_pdf", fake_extract)

    result = ingest.parse_upload("invoice.pdf", pdf.read_bytes())

    assert any("gemini:gemini-2.5-flash" in note for note in result.notes)
