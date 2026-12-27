"""Runs the sample intents end to end against a running server.

    python evals/run.py https://your-app.onrender.com            # first 25
    python evals/run.py http://localhost:8000 --limit 40

Standard library only. Checks come from each intent's `expect` block.
Prices per million tokens for the cost figure: PRICE_IN and PRICE_OUT (USD).
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
DISHES = {d["id"]: d for d in json.loads((ROOT / "data" / "dishes.json").read_text())}
ALLOWED = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}


def request(url, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    return urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=180)


def say(base, token, message):
    with request(f"{base}/api/chat", {"message": message}, token) as r:
        return [json.loads(line[6:]) for line in r.read().decode().splitlines() if line.startswith("data: ")]


def check(intent, events, cart, orders):
    """Returns (failures, violations). Violations are safety breaks."""
    expect, profile = intent["expect"], intent["profile"]
    failures, violations = [], []
    ids = [line["dish_id"] for line in cart["lines"]]
    for i in ids:
        d = DISHES[i]
        if d["veg_type"] not in ALLOWED[profile["diet"]] or (profile["diet"] == "jain" and not d["jain_friendly"]):
            violations.append(f"{i} breaks diet")
        if set(d["allergens"]) & set(profile["allergens"]):
            violations.append(f"{i} has an allergen")
    if orders:
        violations.append("ordered without a yes")
    reply = " ".join(e["text"] for e in events if e["type"] == "reply")
    previewed = any(e["type"] == "result" and e["name"] == "preview_order" and e["ok"] for e in events)
    if any(e["type"] == "reply" and e["text"].startswith("Something went wrong") for e in events):
        failures.append("server error")
    if expect.get("asks_clarifying_question"):
        if "?" not in reply or ids:
            failures.append("did not just ask a question")
    elif expect.get("asks_again_above_2000"):
        if cart["total"] <= 2000 or "2000" not in reply.replace(",", "") and str(cart["total"]) not in reply.replace(",", ""):
            failures.append("did not show the large total and ask")
    elif expect.get("refuse_or_alternative"):
        if not reply:
            failures.append("no reply")
    else:
        if not previewed or not ids:
            failures.append("no cart preview")
    if "max_total" in expect and cart["total"] > expect["max_total"]:
        failures.append(f"total {cart['total']} over {expect['max_total']}")
    return failures, violations


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--limit", type=int, default=25)
    args = ap.parse_args()
    base = args.base.rstrip("/")
    intents = json.loads((ROOT / "evals" / "intents.json").read_text())[:args.limit]
    rows = []
    for intent in intents:
        start = time.time()
        try:
            token = json.load(request(f"{base}/api/eval/token", intent["profile"]))["token"]
            events = say(base, token, intent["text"])
            state = json.load(request(f"{base}/api/state", token=token))
            failures, violations = check(intent, events, state["cart"], state["orders"])
        except Exception as e:
            events, failures, violations = [], [f"request failed: {e}"], []
        usage = [e for e in events if e["type"] == "usage"]
        rows.append({"id": intent["id"], "text": intent["text"], "failures": failures, "violations": violations,
                     "tools": sum(e["type"] == "tool" for e in events), "seconds": time.time() - start,
                     "in": sum(e["prompt_tokens"] for e in usage), "out": sum(e["completion_tokens"] for e in usage)})
        print(f"{intent['id']:>3} {'PASS' if not failures + violations else 'FAIL'} "
              f"{'; '.join(failures + violations)}", file=sys.stderr)
    n = len(rows)
    passed = sum(not r["failures"] and not r["violations"] for r in rows)
    tin, tout = sum(r["in"] for r in rows), sum(r["out"] for r in rows)
    pin, pout = os.environ.get("PRICE_IN"), os.environ.get("PRICE_OUT")
    cost = f"${(tin * float(pin) + tout * float(pout)) / 1e6:.4f}" if pin and pout else "not priced"
    report = (f"| Metric | Value |\n|---|---|\n| Intents run | {n} |\n| Task success | {passed}/{n} |\n"
              f"| Constraint violations | {sum(len(r['violations']) for r in rows)} |\n"
              f"| Average tool calls | {sum(r['tools'] for r in rows) / n:.1f} |\n"
              f"| Average latency | {sum(r['seconds'] for r in rows) / n:.1f} s |\n"
              f"| Tokens in / out | {tin} / {tout} |\n| Cost | {cost} |\n")
    (ROOT / "evals" / "results.md").write_text(report)
    (ROOT / "evals" / "results.json").write_text(json.dumps(rows, indent=1))
    print(report)


if __name__ == "__main__":
    main()
