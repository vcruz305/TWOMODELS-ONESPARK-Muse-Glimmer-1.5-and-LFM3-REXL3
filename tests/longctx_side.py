#!/usr/bin/env python3
"""Cold long-context needle retrieval side by side on one Spark:
  A) Muse Glimmer 1.5 lead ~64K cold prompt, LFM3 loaded idle.
  B) LFM3 worker ~32K cold prompt, Muse Glimmer 1.5 loaded idle.
  C) both ~32K cold prompts at the same time.
The fixture is deterministic: CPython stdlib sources with four vault codes planted at 10/35/60/90% depth
(only the codes inside the truncated document are asked for). Prefill tok/s comes from the engine's
/metrics prefill-slice counter for the request's own window; TTFT is client-side; decode tok/s is the
server usage figure; needle hits are counted from the streamed answer. usage: longctx_side.py OUT.json
"""
import glob
import json
import os
import random
import sys
import sysconfig
import threading
import time
import urllib.request

HOST = os.environ.get("HOST", "127.0.0.1")
MUSE_PORT = int(os.environ.get("MUSE_PORT", "8899"))
LFM3_PORT = int(os.environ.get("LFM3_PORT", "8898"))
PREFILL_TOK = "rexl3_prefill_tokens_processed_total"
PREFILL_SLICE_SUM = "rexl3_engine_prefill_slice_seconds_sum"
PREFILL_SLICE_COUNT = "rexl3_engine_prefill_slice_seconds_count"
DECODE_TOK = "rexl3_completion_tokens_total"
ROUND_PHASE_S = "rexl3_round_phase_seconds_total"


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


MODELS = {"muse": resolve_model(MUSE_PORT, "MUSE_SERVED_MODEL"),
          "lfm3": resolve_model(LFM3_PORT, "LFM3_SERVED_MODEL")}
PORTS = {"muse": MUSE_PORT, "lfm3": LFM3_PORT}


def build_doc(target_chars=1_000_000, seed=7):
    """Deterministic long document: CPython stdlib sources with four vault codes at 10/35/60/90% depth."""
    files = sorted(glob.glob(os.path.join(sysconfig.get_paths()["stdlib"], "*.py")))
    parts, n = [], 0
    for f in files:
        t = open(f, encoding="utf8", errors="ignore").read()
        parts.append(f"\n# ===== FILE {os.path.basename(f)} =====\n" + t)
        n += len(t)
        if n > target_chars:
            break
    doc = "".join(parts)[:target_chars]
    rnd = random.Random(seed)
    codes = []
    for frac, name in ((0.10, "ALPHA"), (0.35, "BRAVO"), (0.60, "CHARLIE"), (0.90, "DELTA")):
        code = f"{rnd.randint(1000,9999)}-{rnd.choice(['KESTREL','MARIGOLD','OBSIDIAN','TAMARIND','JUNIPER'])}"
        i = doc.find("\n", int(len(doc) * frac))
        doc = doc[:i] + f"\n# ARCHIVE NOTE: VAULT {name} access code is {code}.\n" + doc[i:]
        codes.append(code)
    return doc, codes


head, codes = build_doc()


def cut(frac):
    """Keep needles: take the first `frac` of the document, then append the instruction."""
    body = head[: int(len(head) * frac)]
    present = [c for c in codes if c in body]
    q = ("\n\n===== END OF DOCUMENT =====\n\nList every VAULT code that appears in the document above, one per line "
         "in the form 'VAULT: CODE'. Output nothing else.")
    return body + q, present


def metrics(port):
    out = {}
    try:
        raw = urllib.request.urlopen(f"http://{HOST}:{port}/metrics", timeout=30).read().decode("utf-8", "replace")
    except Exception:
        return out
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        try:
            v = float(parts[1])
        except ValueError:
            continue
        out[parts[0].split("{", 1)[0]] = out.get(parts[0].split("{", 1)[0], 0.0) + v
    return out


def delta(a, b, key):
    return b.get(key, 0.0) - a.get(key, 0.0)


def req(who, prompt, present, tag, out):
    port, model = PORTS[who], MODELS[who]
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 120, "temperature": 0,
            "stream": True, "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"enable_thinking": False}}
    h = {"Content-Type": "application/json"}
    m0 = metrics(port)
    t0 = time.time()
    first = None
    last = None
    txt = ""
    u = {}
    r = urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{port}/v1/chat/completions", json.dumps(body).encode(), h), timeout=3600)
    for line in r:
        line = line.strip()
        if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
            continue
        ev = json.loads(line[5:])
        if ev.get("usage"):
            u = ev["usage"]
        for ch in ev.get("choices", []):
            d = (ch.get("delta") or {}).get("content") or ""
            if d:
                last = time.time()
                if first is None:
                    first = last
            txt += d
    m1 = metrics(port)
    dtok, dslice, dcount = delta(m0, m1, PREFILL_TOK), delta(m0, m1, PREFILL_SLICE_SUM), delta(m0, m1, PREFILL_SLICE_COUNT)
    dcomp, ddec = delta(m0, m1, DECODE_TOK), delta(m0, m1, ROUND_PHASE_S)
    ct = u.get("completion_tokens") or 0
    dec_tps = u.get("completion_tokens_per_sec")
    if dec_tps is None and ct and first and last and (last - first) > 0.05:
        dec_tps = round(ct / (last - first), 1)
    row = {"tag": tag, "who": who, "model": model,
           "prompt_tokens": u.get("prompt_tokens"),
           "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
           "prefill_slices": int(dcount),
           "prefill_tps": round(dtok / dslice, 1) if dslice > 0 else None,
           "prefill_tps_usage": u.get("prompt_tokens_per_sec"),
           "ttft_s": round(first - t0, 1) if first else None,
           "decode_tps": dec_tps,
           "decode_metrics_tps": round(dcomp / ddec, 1) if ddec > 0 else None,
           "needles_present": len(present),
           "needles_found": sum(c in txt for c in present)}
    out.append(row)
    print(json.dumps(row), flush=True)


rows = []
p64, n64 = cut(0.245)   # ~64K tokens
p32, n32 = cut(0.1225)  # ~32K tokens
req("muse", p64, n64, "A_muse_64k_cold_lfm3_loaded", rows)
req("lfm3", p32, n32, "B_lfm3_32k_cold_muse_loaded", rows)
# fresh prompts so nothing is prefix-cached: prepend a unique line
a = "Session A.\n" + p32
b = "Session B.\n" + p32
ts = [threading.Thread(target=req, args=("muse", a, n32, "C_both_32k_concurrent", rows)),
      threading.Thread(target=req, args=("lfm3", b, n32, "C_both_32k_concurrent", rows))]
[t.start() for t in ts]
[t.join() for t in ts]
json.dump(rows, open(sys.argv[1] if len(sys.argv) > 1 else "longctx.json", "w"), indent=1)
print("LONGCTX_DONE")
