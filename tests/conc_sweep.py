#!/usr/bin/env python3
"""Subagent concurrency on one Spark: N concurrent LFM3 agent-style requests (system prompt + tool
schemas + ~6K-token working context, 300 output tokens) while the Muse Glimmer 1.5 main agent decodes
one stream continuously. Per N: per-request decode tok/s, aggregate LFM3 tok/s, p50/p95 latency, TTFT,
Muse main-agent tok/s, errors, MemAvailable minimum.
Usage: conc_sweep.py OUT.json N1,N2,...  [--no-muse]
"""
import json
import os
import random
import re
import statistics as st
import sys
import threading
import time
import urllib.request

HOST = os.environ.get("HOST", "127.0.0.1")
MUSE_PORT = int(os.environ.get("MUSE_PORT", "8899"))
LFM3_PORT = int(os.environ.get("LFM3_PORT", "8898"))
OUT, NS = sys.argv[1], [int(x) for x in sys.argv[2].split(",")]
WITH_MUSE = "--no-muse" not in sys.argv and "--no-qwen" not in sys.argv


def resolve_model(port, env_name):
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


LFM3_MODEL = resolve_model(LFM3_PORT, "LFM3_SERVED_MODEL")
MUSE_MODEL = resolve_model(MUSE_PORT, "MUSE_SERVED_MODEL")
TOOLS = [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object",
          "properties": {"path": {"type": "string"}, "command": {"type": "string"}, "pattern": {"type": "string"}}}}}
         for n, d in [("read_file", "Read a file"), ("terminal", "Run a shell command"), ("search_files", "Search files"),
                      ("write_file", "Write a file"), ("patch", "Edit a file"), ("web_search", "Search the web")]]
SYSTEM = ("You are a focused subagent. Complete the task using the provided context and tools, then return a "
          "structured summary: what you did, what you found, files modified, issues. " * 8)


def context_blob(seed, words=4200):
    rnd = random.Random(seed)
    vocab = ("def class return import self value config server request response error handler cache token "
             "worker queue thread memory buffer stream parse json yaml path file line index offset result").split()
    lines = []
    for i in range(words // 12):
        lines.append(f"{i:04d}: " + " ".join(rnd.choice(vocab) for _ in range(12)))
    return "\n".join(lines)


def agent_req(i, n, res):
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Task {i}: Below is a log excerpt from service #{i}. Summarize the main recurring "
             f"themes in a detailed technical paragraph (about 250 words). Do not call tools.\n\n" + context_blob(i * 7919 + n)}]
    # rexl3-serve accepts tool_choice "auto"/"none" only; force a text answer so LFM3 does not emit a tool_call.
    body = {"model": LFM3_MODEL, "messages": msgs, "tools": TOOLS, "tool_choice": "none", "max_tokens": 300,
            "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.time(); first = None; usage = {}; err = None
    try:
        r = urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{LFM3_PORT}/v1/chat/completions", json.dumps(body).encode(),
              {"Content-Type": "application/json"}), timeout=1800)
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            ev = json.loads(line[5:])
            if ev.get("usage"):
                usage = ev["usage"]
            for ch in ev.get("choices", []):
                if (ch.get("delta") or {}).get("content") and first is None:
                    first = time.time()
    except Exception as e:
        err = repr(e)[:200]
    t1 = time.time()
    ct = usage.get("completion_tokens") or 0
    tps = usage.get("completion_tokens_per_sec")
    if tps is None and ct and first and (t1 - first) > 0.05:
        tps = ct / (t1 - first)
    res.append({"i": i, "err": err, "ttft": (first - t0) if first else None, "lat": t1 - t0,
                "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                "decode_tps": tps, "t0": t0, "t1": t1})


MUSE = {"tps": [], "stop": False}


def muse_loop():
    while not MUSE["stop"]:
        body = {"model": MUSE_MODEL, "messages": [{"role": "user", "content":
                "Write a long, detailed essay on the history of compilers. No lists."}], "max_tokens": 400,
                "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}}
        t0 = time.time()
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{MUSE_PORT}/v1/chat/completions",
                    json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=900))
            u = d.get("usage") or {}
            tps = u.get("completion_tokens_per_sec")
            if tps is None and u.get("completion_tokens"):
                tps = u["completion_tokens"] / max(time.time() - t0, 1e-6)
            MUSE["tps"].append((t0, tps))   # record request start so in-flight samples count during the window
        except Exception:
            MUSE["tps"].append((time.time(), None))


def memavail():
    try:
        return int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1024
    except Exception:
        return None


results = []
for n in NS:
    if WITH_MUSE:
        MUSE.update(tps=[], stop=False)
        mt = threading.Thread(target=muse_loop, daemon=True)
        mt.start()
        time.sleep(3)
    mem_min = [memavail()]
    done = threading.Event()

    def memwatch():
        while not done.is_set():
            v = memavail()
            if v is not None:
                mem_min[0] = v if mem_min[0] is None else min(mem_min[0], v)
            time.sleep(0.5)

    mw = threading.Thread(target=memwatch, daemon=True)
    mw.start()
    res = []
    T0 = time.time()
    ths = [threading.Thread(target=agent_req, args=(i, n, res)) for i in range(n)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    T1 = time.time()
    done.set()
    if WITH_MUSE:
        MUSE["stop"] = True
        mt.join(timeout=900)
    ok = [r for r in res if not r["err"]]
    toks = sum(r["completion_tokens"] or 0 for r in ok)
    mv = [v for (t, v) in MUSE["tps"] if v and t <= T1 + 1] if WITH_MUSE else []
    row = {"n": n, "ok": len(ok), "errors": [r["err"] for r in res if r["err"]][:3],
           "prompt_tokens_median": st.median([r["prompt_tokens"] for r in ok if r["prompt_tokens"]]) if ok else None,
           "per_req_decode_tps_median": round(st.median([r["decode_tps"] for r in ok if r["decode_tps"]]), 2) if [r for r in ok if r["decode_tps"]] else None,
           "aggregate_out_tps": round(toks / (T1 - T0), 1),
           "lat_p50_s": round(st.median([r["lat"] for r in ok]), 1) if ok else None,
           "lat_max_s": round(max(r["lat"] for r in ok), 1) if ok else None,
           "ttft_p50_s": round(st.median([r["ttft"] for r in ok if r["ttft"]]), 2) if [r for r in ok if r["ttft"]] else None,
           "ttft_max_s": round(max(r["ttft"] for r in ok if r["ttft"]), 2) if [r for r in ok if r["ttft"]] else None,
           "muse_main_tps_median": round(st.median(mv), 1) if mv else None, "muse_samples": len(mv),
           "memavail_min_mib": mem_min[0], "wall_s": round(T1 - T0, 1)}
    results.append(row)
    print(json.dumps(row), flush=True)
    json.dump({"with_muse": WITH_MUSE, "rows": results}, open(OUT, "w"), indent=1)
    time.sleep(5)
print("SWEEP_DONE")
