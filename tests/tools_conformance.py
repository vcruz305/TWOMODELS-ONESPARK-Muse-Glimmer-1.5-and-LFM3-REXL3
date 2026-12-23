#!/usr/bin/env python3
"""Tool-calling conformance for both rexl3-serve servers (OpenAI chat.completions, non-stream + stream).
Cases per server (7): single call, auto with zero calls, parallel two calls, each in
non-stream and stream mode, plus a tool-result round trip. rexl3-serve accepts tool_choice
"auto"/"none" only (never "required"), so prompts ask for the tool explicitly. Served model names
are resolved from /v1/models on each port. usage: tools_conformance.py [muse] [lfm3]
"""
import json
import os
import sys
import urllib.request

HOST = os.environ.get("HOST", "127.0.0.1")
MUSE_PORT = int(os.environ.get("MUSE_PORT", "8899"))
LFM3_PORT = int(os.environ.get("LFM3_PORT", "8898"))


def resolve_model(port, env_name):
    """The server's advertised model id: the env override when advertised, else the single served id."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/v1/models", timeout=10) as r:
            ids = [m.get("id") for m in (json.load(r).get("data") or []) if m.get("id")]
    except Exception:
        ids = []
    want = os.environ.get(env_name, "")
    if want and want in ids:
        return want
    if len(ids) == 1:
        return ids[0]
    return want or (ids[0] if ids else "")


EP = {
    "muse": (f"http://{HOST}:{MUSE_PORT}/v1", resolve_model(MUSE_PORT, "MUSE_SERVED_MODEL")),
    "lfm3": (f"http://{HOST}:{LFM3_PORT}/v1", resolve_model(LFM3_PORT, "LFM3_SERVED_MODEL")),
}
TOOLS = [
    {"type": "function", "function": {"name": "read_file", "description": "Read a text file",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "terminal", "description": "Run a shell command",
     "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "timeout": {"type": "integer"}}, "required": ["command"]}}},
]


def call(who, messages, stream=False, **kw):
    base, model = EP[who]
    body = {"model": model, "messages": messages, "tools": TOOLS, "temperature": 0, "max_tokens": 600,
            "stream": stream, "chat_template_kwargs": {"enable_thinking": False}, **kw}
    h = {"Content-Type": "application/json"}
    r = urllib.request.urlopen(urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(), h), timeout=600)
    if not stream:
        d = json.load(r)
        ch = d["choices"][0]
        m = ch["message"]
        return m.get("content"), m.get("tool_calls") or [], ch["finish_reason"]
    calls = {}
    content = ""
    finish = None
    for line in r:
        line = line.strip()
        if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
            continue
        ev = json.loads(line[5:])
        for ch in ev.get("choices", []):
            dl = ch.get("delta") or {}
            content += dl.get("content") or ""
            for tc in dl.get("tool_calls") or []:
                c = calls.setdefault(tc.get("index", 0), {"id": None, "name": "", "arguments": ""})
                c["id"] = tc.get("id") or c["id"]
                f = tc.get("function") or {}
                c["name"] += f.get("name") or ""
                c["arguments"] += f.get("arguments") or ""
            finish = ch.get("finish_reason") or finish
    return content, [{"id": c["id"], "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls.values()], finish


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" | " + detail if detail else ""), flush=True)
    return cond


results = {}
for who in sys.argv[1:] or ["muse", "lfm3"]:
    ok = []
    for stream in (False, True):
        tag = f"{who}/{'stream' if stream else 'nonstream'}"
        c, tc, fin = call(who, [{"role": "user", "content": "Please call the read_file tool with path=/etc/hostname."}], stream)
        args = {}
        try:
            args = json.loads(tc[0]["function"]["arguments"]) if tc else {}
        except Exception:
            pass
        ok.append(check(f"{tag} single call",
                        len(tc) == 1 and tc[0]["function"]["name"] == "read_file" and args.get("path") == "/etc/hostname" and fin == "tool_calls",
                        json.dumps(tc)[:160]))
        c, tc, fin = call(who, [{"role": "user", "content": "What is 2+2? Answer directly, no tools."}], stream)
        ok.append(check(f"{tag} auto zero calls", not tc and c and "4" in c and fin == "stop", repr(c)[:80]))
        c, tc, fin = call(who, [{"role": "user", "content": "Call these two tools in parallel: read_file({\"path\":\"/etc/hostname\"}) and terminal({\"command\":\"uptime\"}). You must call both tools now."}], stream)
        names = sorted(t["function"]["name"] for t in tc)
        ok.append(check(f"{tag} parallel two calls", names == ["read_file", "terminal"], str(names)))
    # tool-result round trip
    c, tc, fin = call(who, [{"role": "user", "content": "Please call the read_file tool with path=/etc/hostname, then tell me the hostname."}], False)
    msgs = [{"role": "user", "content": "Please call the read_file tool with path=/etc/hostname, then tell me the hostname."},
            {"role": "assistant", "content": c or "", "tool_calls": [{"id": tc[0]["id"] or "call_0", "type": "function", "function": tc[0]["function"]}]} if tc else {"role": "assistant", "content": ""},
            {"role": "tool", "tool_call_id": (tc[0]["id"] if tc else "call_0") or "call_0", "content": "example-host-7f3a\n"}]
    c2, tc2, fin2 = call(who, msgs, False)
    ok.append(check(f"{who} tool-result round trip", bool(tc) and not tc2 and c2 and "example-host-7f3a" in c2, repr(c2)[:100]))
    results[who] = (sum(ok), len(ok))
print("SUMMARY", json.dumps(results))
