#!/usr/bin/env python3
"""Batched decode scaling through rexl3-serve: N concurrent short prompts (~60 tokens), 256 tokens out,
greedy, streamed with stream_options.include_usage. Reports client decode tok/s (usage completion_tokens
over the overlapped decode window) AND live /metrics deltas for the same window:
  engine prefill slice tok/s = delta(rexl3_prefill_tokens_processed_total)
                               / delta(rexl3_engine_prefill_slice_seconds_sum)
  engine decode tok/s        = delta(rexl3_completion_tokens_total)
                               / delta(rexl3_round_phase_seconds_total{phase=draft|verify|commit})
usage: batch_decode.py PORT N1,N2,.. [label]
"""
import json
import os
import statistics as st
import sys
import threading
import time
import urllib.request

PORT = int(sys.argv[1])
NS = [int(x) for x in sys.argv[2].split(",")]
LABEL = sys.argv[3] if len(sys.argv) > 3 else ""
HOST = os.environ.get("HOST", "127.0.0.1")
MUSE_PORT = int(os.environ.get("MUSE_PORT", "8899"))
LFM3_PORT = int(os.environ.get("LFM3_PORT", "8898"))
IS_LFM3 = PORT == LFM3_PORT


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


MODEL = resolve_model(PORT, "LFM3_SERVED_MODEL" if IS_LFM3 else "MUSE_SERVED_MODEL")
TOPICS = ["rivers", "compilers", "volcanoes", "bridges", "satellites", "glaciers", "printing presses", "railways",
          "lighthouses", "deserts", "coral reefs", "telescopes", "windmills", "canals", "forests", "harbors"]
PREFILL_TOK = "rexl3_prefill_tokens_processed_total"
PREFILL_SLICE_SUM = "rexl3_engine_prefill_slice_seconds_sum"
PREFILL_SLICE_COUNT = "rexl3_engine_prefill_slice_seconds_count"
DECODE_TOK = "rexl3_completion_tokens_total"
ROUND_PHASE_S = "rexl3_round_phase_seconds_total"


def metrics():
    """Sum every Prometheus sample by metric name (labels collapsed)."""
    out = {}
    try:
        raw = urllib.request.urlopen(f"http://{HOST}:{PORT}/metrics", timeout=30).read().decode("utf-8", "replace")
    except Exception:
        return out
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        name = parts[0].split("{", 1)[0]
        try:
            v = float(parts[1])
        except ValueError:
            continue
        out[name] = out.get(name, 0.0) + v
    return out


def metric_delta(a, b):
    d = {k: b.get(k, 0.0) - a.get(k, 0.0) for k in {PREFILL_TOK, PREFILL_SLICE_SUM, PREFILL_SLICE_COUNT, DECODE_TOK, ROUND_PHASE_S}}
    ps, pt = d[PREFILL_SLICE_SUM], d[PREFILL_TOK]
    ds, ct = d[ROUND_PHASE_S], d[DECODE_TOK]
    return {
        "prefill_tokens": int(pt),
        "prefill_slices": int(d[PREFILL_SLICE_COUNT]),
        "prefill_slice_tps": round(pt / ps, 1) if ps > 0 else None,
        "decode_tokens": int(ct),
        "decode_metrics_tps": round(ct / ds, 1) if ds > 0 else None,
    }


def one(i, out):
    body = {"model": MODEL, "messages": [{"role": "user", "content": f"Write a long flowing essay about {TOPICS[i % 16]} (variant {i}). No lists."}],
            "max_tokens": 256, "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"enable_thinking": False}}
    h = {"Content-Type": "application/json"}
    t0 = time.time()
    first = None
    last = None
    u = {}
    r = urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{PORT}/v1/chat/completions", json.dumps(body).encode(), h), timeout=1800)
    for line in r:
        line = line.strip()
        if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
            continue
        ev = json.loads(line[5:])
        if ev.get("usage"):
            u = ev["usage"]
        for ch in ev.get("choices", []):
            if (ch.get("delta") or {}).get("content"):
                last = time.time()
                first = first or last
    ct = u.get("completion_tokens", 0) or 0
    tps = u.get("completion_tokens_per_sec")
    if tps is None and ct and first and last and (last - first) > 0.05:
        tps = ct / (last - first)
    out.append({"first": first, "last": last, "t0": t0, "ct": ct, "tps": tps})


for n in NS:
    m0 = metrics()
    t_start = time.time()
    out = []
    ths = [threading.Thread(target=one, args=(i, out)) for i in range(n)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    m1 = metrics()
    lo = max(o["first"] for o in out)
    hi = min(o["last"] for o in out)   # window where all n are decoding
    toks = sum(o["ct"] for o in out)
    span = max(o["last"] for o in out) - min(o["first"] for o in out)
    tps_vals = [o["tps"] for o in out if o["tps"]]
    row = {"label": LABEL, "model": MODEL, "n": n,
           "per_req_tps_median": round(st.median(tps_vals), 2) if tps_vals else None,
           "aggregate_tps": round(toks / span, 1) if span > 0 else None,
           "all_decoding_window_s": round(hi - lo, 1) if hi > lo else 0.0,
           "tokens": toks, "wall_s": round(time.time() - t_start, 1),
           "metrics": metric_delta(m0, m1)}
    print(json.dumps(row), flush=True)
    time.sleep(2)
