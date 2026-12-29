"""The three SDKs against a local server that speaks each wire format. No live provider is contacted."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from provenquery.errors import LLMError
from provenquery.llm.prompts import Narrative
from provenquery.llm.providers import PROVIDERS, Usage, cost_usd
from provenquery.settings_store import LLMSettings


class Stub:
    def __init__(self) -> None:
        self.text, self.status, self.stop = json.dumps({"summary": "ok"}), 200, "end_turn"
        self.seen: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def reply(self, path: str) -> dict[str, Any]:
        if self.status != 200:
            return {"type": "error", "error": {"type": "api_error", "message": "no", "code": self.status, "status": "X"}}
        if "messages" in path:
            return {"id": "m", "type": "message", "role": "assistant", "model": "m", "content": [{"type": "text", "text": self.text}], "stop_reason": self.stop, "stop_sequence": None, "usage": {"input_tokens": 11, "output_tokens": 7}}
        if "chat/completions" in path:
            return {"id": "c", "object": "chat.completion", "created": 1, "model": "m", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": self.text}}], "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}}
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": self.text}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}}


@pytest.fixture
def stub() -> Iterator[tuple[Stub, str]]:
    s = Stub()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            s.seen.append((self.path, body, {k.lower(): v for k, v in self.headers.items()}))
            data = json.dumps(s.reply(self.path)).encode()
            self.send_response(s.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.send_header("x-should-retry", "false")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: Any) -> None: ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield s, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


NAMES = ["anthropic", "openai", "gemini"]


def make(name: str, url: str) -> Any:
    return PROVIDERS[name]("test-key-123", LLMSettings(provider=name, model="some-model", base_url=url))


@pytest.mark.parametrize("name", NAMES)
def test_structured_answer_and_usage(stub: tuple[Stub, str], name: str) -> None:
    s, url = stub
    out, usage = make(name, url).generate("system text", "user text", Narrative)
    assert out.summary == "ok" and (usage.input_tokens, usage.output_tokens) == (11, 7)
    _path, body, _ = s.seen[0]
    sent = json.dumps(body)
    assert "system text" in sent and "user text" in sent and '"summary"' in sent  # the schema is part of the request


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("text", ['{"other": 1}', "not json"])
def test_answer_outside_the_schema_is_an_error(stub: tuple[Stub, str], name: str, text: str) -> None:
    stub[0].text = text
    with pytest.raises(LLMError):
        make(name, stub[1]).generate("s", "u", Narrative)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("status", [401, 400])
def test_http_errors_are_reported_without_the_key(stub: tuple[Stub, str], name: str, status: int) -> None:
    stub[0].status = status
    with pytest.raises(LLMError) as e:
        make(name, stub[1]).generate("s", "u", Narrative)
    assert "test-key-123" not in str(e.value)


def test_refusal_is_an_error(stub: tuple[Stub, str]) -> None:
    stub[0].stop = "refusal"
    with pytest.raises(LLMError):
        make("anthropic", stub[1]).generate("s", "u", Narrative)


def test_cost_is_only_stated_with_known_prices() -> None:
    u = Usage(1_000_000, 100_000)
    assert cost_usd(LLMSettings(input_price_per_mtok=4, output_price_per_mtok=20), u) == 6
    assert cost_usd(LLMSettings(input_price_per_mtok=None), u) is None
