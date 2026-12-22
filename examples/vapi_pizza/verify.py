"""Check provider evidence without starting another call or printing the transcript."""

import json
import os
import subprocess

from agent_studio.voice_worker import VapiCall

from .squad import PRICE, SQUAD


def quotes(messages):
    pending = {}
    results = []
    tool_names = {}
    for message in messages:
        if message["role"] == "tool_calls":
            for call in message["toolCalls"]:
                key = call["id"]
                if not isinstance(key, str) or not key or key in tool_names:
                    raise ValueError("Invalid tool call ID")
                fn = call["function"]
                tool_names[key] = fn["name"]
                if fn["name"] == "price_pizza":
                    args = fn["arguments"]
                    pending[key] = json.loads(args) if isinstance(args, str) else args
        if message["role"] == "tool_call_result":
            key = message["toolCallId"]
            if message.get("name") == "price_pizza":
                if key not in pending:
                    raise RuntimeError("Unmatched or duplicate pricing result.")
                results.append((pending.pop(key), json.loads(message["result"])))
            elif tool_names.get(key) == "price_pizza":
                raise RuntimeError("Pricing result has the wrong tool name.")
    if pending or not results:
        raise RuntimeError("No complete pricing evidence. Check the call in Vapi.")
    # Only the local source is executable. Provider arguments travel as JSON on stdin.
    code = (
        "function quote(args) {\n" + PRICE["code"] + "\n}\n"
        "const carts = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify(carts.map(quote)))"
    )
    replay = subprocess.run(
        ["node", "-e", code],
        input=json.dumps([args for args, _ in results], allow_nan=False),
        env={"PATH": os.environ["PATH"]},
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    expected = json.loads(replay.stdout)
    actual = [result for _, result in results]
    if not all(p["ok"] for p in expected) or json.dumps(actual, sort_keys=True) != json.dumps(
        expected, sort_keys=True
    ):
        raise RuntimeError("Pricing failed or differs from the local menu.")
    return expected


async def verify_call(account, call_id):
    account, catalog = await account.discover()
    matches = [item for item in catalog if item.kind == "squad" and item.name == SQUAD]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one Juniper Pizza Demo squad.")
    adapter = next(iter(account.named_targets(matches).values()))[0]
    call = await VapiCall(adapter.factory)._call(call_id)
    if call.get("status") != "ended":
        raise RuntimeError("Wait for Vapi to finish processing the call.")
    return quotes(call["artifact"]["messages"])
