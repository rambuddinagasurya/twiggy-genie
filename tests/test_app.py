"""Real server, real MCP client; only the language model is scripted."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

from twiggy import agent


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "DB_PATH": str(tmp_path_factory.mktemp("db") / "t.db"),
           "DATA_DIR": str(tmp_path_factory.mktemp("nodata"))}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", str(port)], env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(url + "/health", trust_env=False)
            break
        except httpx.ConnectError:
            time.sleep(0.1)
    yield url
    p.terminate()
    p.wait()


def token(base):
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500}
    return httpx.post(base + "/api/eval/token", json=body, trust_env=False).json()["token"]


def call(name, **args):
    return {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}


def turn(base, tok, session, message, script):
    async def model(history, tools):
        assert len(tools) == 8
        step = script.pop(0)
        return step(history) if callable(step) else step

    async def run():
        return [e async for e in agent.chat(message, session, tok, base + "/mcp", model)]
    return asyncio.run(run())


def confirmation(history):
    for m in reversed(history):
        if m["role"] == "tool" and "confirmation_id" in m["content"]:
            return json.loads(m["content"])["confirmation_id"]


say = {"role": "assistant", "content": "ok"}


def test_order_needs_a_yes_in_a_later_turn(base):
    tok, session = token(base), {}
    place = lambda h: call("place_order", confirmation_id=confirmation(h))
    first = turn(base, tok, session, "order paneer tikka", [
        call("add_to_cart", dish_id="d4"), call("preview_order"), place, say])
    blocked = [e for e in first if e["type"] == "result" and e["name"] == "place_order"]
    assert not blocked[0]["ok"]
    second = turn(base, tok, session, "yes", [place, say])
    assert [e for e in second if e["type"] == "result"][0]["ok"]


def test_allergen_is_refused_over_mcp(base):
    events = turn(base, token(base), {}, "dosa", [call("add_to_cart", dish_id="d2"), say])
    assert "contains peanut" in events[1]["text"]


def test_bad_token_is_rejected(base):
    events = turn(base, "wrong", {}, "cart", [call("view_cart"), say])
    assert not events[1]["ok"]


@pytest.mark.parametrize("text,expected", [("yes", True), ("haan", True), ("yes but add one", False),
                                          ("no", False), ("maybe", False)])
def test_yes(text, expected):
    assert agent.is_yes(text) is expected
