from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import assistant_agent
from app.assistant_evidence import Fact
from app.main import app


def test_proxy_takes_rightmost_public_address(monkeypatch):
    from app.proxy_headers import TrustedProxy
    seen = {}

    async def inner(scope, receive, send):
        seen.update(client=scope["client"], scheme=scope["scheme"], headers=dict(scope["headers"]))

    proxy = TrustedProxy(inner)
    proxy.enabled = True
    scope = {"type": "http", "scheme": "http", "client": ("10.0.0.5", 1), "headers": [
        (b"x-forwarded-for", b"6.6.6.6, 8.8.4.4, 10.1.2.3"), (b"x-forwarded-proto", b"https")]}
    import asyncio
    asyncio.run(proxy(scope, None, None))
    assert seen["client"][0] == "8.8.4.4"  # forged leftmost entry ignored, internal hop skipped
    assert seen["scheme"] == "https"
    assert b"x-forwarded-for" not in seen["headers"]


class FakeMessages:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


def block(**kw):
    return SimpleNamespace(**kw)


def test_agent_runs_tools_and_keeps_only_cited_app_sources(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    replies = [
        SimpleNamespace(stop_reason="tool_use", content=[block(type="tool_use", id="t1", name="search_product_guide",
                                                               input={"query": "csv"})]),
        SimpleNamespace(stop_reason="end_turn", content=[block(type="text", text="Upload a UTF-8 CSV [1]. See evil.example [9].")]),
    ]
    fake = FakeMessages(replies)
    monkeypatch.setattr(assistant_agent, "_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=fake)))
    facts = [Fact("UTF-8 CSV only.", "CSV intake", "/intake"), Fact("1 MiB limit.", "CSV intake", "/intake")]
    tools = assistant_agent.build_tools(product=lambda q: facts, demo=None, workspace=None, invoice=None, support=None)
    text, cited = assistant_agent.answer("How do I upload?", tools)
    assert "[1]" in text and cited == [facts[0]]
    assert [t["name"] for t in fake.calls[0]["tools"]] == ["search_product_guide"]


def test_agent_falls_back_when_answer_is_uncited(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    fake = FakeMessages([SimpleNamespace(stop_reason="end_turn", content=[block(type="text", text="Trust me.")])])
    monkeypatch.setattr(assistant_agent, "_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=fake)))
    tools = assistant_agent.build_tools(product=lambda q: [], demo=None, workspace=None, invoice=None, support=None)
    assert assistant_agent.answer("hi there", tools) is None


def test_agent_disabled_without_key_keeps_evidence_mode(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1)) as client:
        assert client.get("/api/v1/assistant/status").json()["engine"] in ("evidence", "local")
        answer = client.post("/api/v1/assistant/ask", json={"question": "How do I upload a CSV?"},
                             headers={"X-Nexus-Request": "1"}).json()
        assert answer["mode"] in ("evidence", "local_model")
