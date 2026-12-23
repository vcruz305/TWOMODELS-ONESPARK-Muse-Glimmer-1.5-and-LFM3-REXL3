"""Offline checks: no GPU, servers or downloads needed. Runs on macOS and Linux."""
import json
import os
import re
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLEAN_PREFIXES = ("MUSE_", "LFM3_", "TWOMODEL_", "REXL3_")
CLEAN_EXACT = {"MODELS_DIR", "MEM_FLOOR_MIB", "HOST", "LOG_DIR", "SKIP_MUSE", "SKIP_LFM3",
               "FORCE_DOWNLOAD", "CLEAN_BUILD_TARGET", "SKIP_BUILD"}


def base_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(CLEAN_PREFIXES) and k not in CLEAN_EXACT}
    env.update(extra)
    return env


def env_query(expr, **extra):
    """Source bin/env.sh in a clean environment and evaluate a bash expression."""
    return subprocess.run(["bash", "-c", f"source {ROOT / 'bin/env.sh'}; {expr}"],
                          capture_output=True, text=True, env=base_env(**extra))


FIELDS = ["MUSE_VARIANT", "LFM3_VARIANT", "MUSE_PORT", "LFM3_PORT", "HOST", "MUSE_SLOTS",
          "MUSE_MAX_MODEL_LEN", "MUSE_KV_DTYPE", "MUSE_THINKING", "MUSE_PREFIX_CACHE", "LFM3_SLOTS",
          "LFM3_SPEC", "LFM3_PREFILL_CHUNK", "LFM3_PREFIX_CACHE", "LFM3_FP8_PREFILL", "MEM_FLOOR_MIB",
          "MUSE_NEED_MIB", "MUSE_PACK_NAME", "LFM3_PACK_NAME", "LFM3_DRAFT_NAME", "MUSE_DRAFT_NAME",
          "MUSE_SERVED_MODEL", "LFM3_SERVED_MODEL", "MUSE_BIN", "LFM3_BIN", "MODELS_DIR",
          "MUSE_MODEL_DIR", "MUSE_DRAFT_DIR", "LFM3_MODEL_DIR", "LFM3_DRAFT_DIR"]


def env_defaults(**extra):
    expr = 'printf "%s\\n" ' + " ".join(f'"${f}"' for f in FIELDS)
    r = env_query(expr, **extra)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    vals = r.stdout.splitlines()
    return dict(zip(FIELDS, vals))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def proc_start(pid):
    r = subprocess.run(["bash", "-c", f"source {ROOT / 'bin/env.sh'}; proc_start {pid}"], capture_output=True, text=True)
    return r.stdout.strip()


def listening(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


class Shell(unittest.TestCase):
    def test_scripts_parse(self):
        scripts = list((ROOT / "bin").glob("*.sh")) + list((ROOT / "tests").glob("*.sh")) + list((ROOT / "hermes").glob("*.sh"))
        self.assertGreaterEqual(len(scripts), 10)
        for f in scripts:
            self.assertEqual(subprocess.run(["bash", "-n", str(f)], capture_output=True).returncode, 0, f)

    def test_scripts_executable(self):
        for f in list((ROOT / "bin").glob("*.sh")) + [ROOT / "hermes/install.sh", ROOT / "hermes/patch_hermes.sh",
                                                      ROOT / "tests/run_all.sh"]:
            self.assertTrue(os.access(f, os.X_OK), f"{f} is not executable")

    def test_no_runtime_pins(self):
        # The two binaries track the latest branch heads (PR #238 / PR #250); nothing is pinned.
        for f in (ROOT / "bin").glob("*.sh"):
            t = f.read_text()
            self.assertNotRegex(t, r"\b[0-9a-f]{40}\b", f"{f} contains a pinned 40-hex commit")
        env = (ROOT / "bin/env.sh").read_text()
        self.assertRegex(env, r'MUSE_REXL3_REF="\$\{MUSE_REXL3_REF:-\}"')
        self.assertRegex(env, r'LFM3_REXL3_REF="\$\{LFM3_REXL3_REF:-\}"')
        self.assertIn('MUSE_REXL3_BRANCH="${MUSE_REXL3_BRANCH:-engine/muse-glimmer-1-5}"', env)
        self.assertIn('LFM3_REXL3_BRANCH="${LFM3_REXL3_BRANCH:-engine/lfm3-family}"', env)
        self.assertIn("https://github.com/REXL3/REXL3.git", env)
        setup = (ROOT / "bin/setup.sh").read_text()
        self.assertIn("REXL3_CUDA_ARCH", setup)
        self.assertIn("cargo", setup)
        self.assertIn("--release --locked --bin rexl3-serve", setup)
        self.assertIn("CLEAN_BUILD_TARGET", setup)
        self.assertIn("MUSE_BIN_EXPLICIT", setup)
        self.assertIn("LFM3_BIN_EXPLICIT", setup)

    def test_up_backgrounds_in_current_shell(self):
        # A "( ... & echo $! > pid )" subshell waits for the background server and up.sh never returns.
        t = (ROOT / "bin/up.sh").read_text()
        self.assertNotRegex(t, r"\(\s*cd [^)]*&\s*echo \$!", "server must be backgrounded in up.sh's own shell")
        self.assertEqual(t.count("setsid nohup"), 3)

    def test_up_waits_on_health_and_models(self):
        t = (ROOT / "bin/up.sh").read_text()
        self.assertIn("/health", t)
        self.assertIn("/v1/models", t)
        self.assertIn("MUSE_NEED_MIB", t)
        self.assertIn("MEM_FLOOR_MIB", t)
        self.assertIn("cleanup", t)
        self.assertIn("stopping servers started by this run", t)
        # LFM3 (worker) starts before the Muse Glimmer 1.5 lead.
        self.assertLess(t.index("starting LFM3"), t.index("starting Muse Glimmer 1.5"))

    def test_run_all_preflight_and_exports(self):
        t = (ROOT / "tests/run_all.sh").read_text()
        self.assertRegex(t, r"export [^\n]*MUSE_PORT")
        self.assertIn("servers not ready", t)
        self.assertIn("/health", t)
        self.assertIn("/v1/models", t)
        self.assertIn("exit $rc", t)
        self.assertIn("results-$(date", t)

    def test_defaults(self):
        d = env_defaults()
        self.assertEqual((d["MUSE_VARIANT"], d["LFM3_VARIANT"]), ("base", "1.7b"))
        self.assertEqual((d["MUSE_PORT"], d["LFM3_PORT"], d["HOST"]), ("8899", "8898", "127.0.0.1"))
        self.assertEqual((d["MUSE_SLOTS"], d["MUSE_MAX_MODEL_LEN"], d["MUSE_KV_DTYPE"], d["MUSE_THINKING"], d["MUSE_PREFIX_CACHE"]),
                         ("4", "262144", "q4", "template", "on"))
        self.assertEqual((d["LFM3_SLOTS"], d["LFM3_SPEC"], d["LFM3_PREFILL_CHUNK"], d["LFM3_PREFIX_CACHE"], d["LFM3_FP8_PREFILL"]),
                         ("4", "auto", "4096", "on", "1"))
        self.assertEqual((d["MUSE_NEED_MIB"], d["MEM_FLOOR_MIB"]), ("28672", "6144"))
        self.assertEqual(d["MUSE_PACK_NAME"], "Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw")
        self.assertEqual(d["MUSE_DRAFT_NAME"], "Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw")
        self.assertEqual(d["LFM3_PACK_NAME"], "LFM3-1.7B-SAGE-REXL3-8.00bpw")
        self.assertEqual(d["LFM3_DRAFT_NAME"], "LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir")
        self.assertEqual(d["MUSE_SERVED_MODEL"], d["MUSE_PACK_NAME"])
        self.assertEqual(d["LFM3_SERVED_MODEL"], d["LFM3_PACK_NAME"])
        self.assertTrue(d["MUSE_BIN"].endswith("/bin/rexl3-serve-muse"))
        self.assertTrue(d["LFM3_BIN"].endswith("/bin/rexl3-serve-lfm3"))
        self.assertTrue(d["MODELS_DIR"].endswith("/models"))

    def test_variant_and_env_overrides(self):
        m = env_defaults(MUSE_VARIANT="metamusil")
        self.assertEqual(m["MUSE_PACK_NAME"], "METAMUSIL-1.5-SAGE-REXL3-4.38bpw")
        self.assertEqual(m["MUSE_SERVED_MODEL"], "METAMUSIL-1.5-SAGE-REXL3-4.38bpw")
        self.assertEqual(m["MUSE_DRAFT_NAME"], "Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw")
        for k in ("MUSE_PACK_NAME", "MUSE_DRAFT_NAME", "LFM3_PACK_NAME", "LFM3_DRAFT_NAME"):
            self.assertTrue(m["MUSE_MODEL_DIR"].endswith(m["MUSE_PACK_NAME"]))
        v = env_defaults(LFM3_VARIANT="vl-2b")
        self.assertEqual(v["LFM3_PACK_NAME"], "LFM3-VL-2B-SAGE-REXL3-8.00bpw")
        self.assertEqual(v["LFM3_DRAFT_NAME"], "LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir")
        self.assertEqual(v["LFM3_SERVED_MODEL"], "LFM3-VL-2B-SAGE-REXL3-8.00bpw")
        o = env_defaults(MUSE_PORT="9901", LFM3_PORT="9902", MEM_FLOOR_MIB="1234", MUSE_NEED_MIB="4321",
                         LFM3_FP8_PREFILL="0", MUSE_SLOTS="2", LFM3_SLOTS="6", HOST="127.0.0.2",
                         MUSE_MODEL_DIR="/tmp/m", LFM3_MODEL_DIR="/tmp/l", LFM3_DRAFT_DIR="/tmp/ld",
                         MUSE_BIN="/tmp/muse-bin", LFM3_BIN="/tmp/lfm3-bin")
        self.assertEqual((o["MUSE_PORT"], o["LFM3_PORT"], o["HOST"]), ("9901", "9902", "127.0.0.2"))
        self.assertEqual((o["MEM_FLOOR_MIB"], o["MUSE_NEED_MIB"]), ("1234", "4321"))
        self.assertEqual((o["LFM3_FP8_PREFILL"], o["MUSE_SLOTS"], o["LFM3_SLOTS"]), ("0", "2", "6"))
        self.assertEqual((o["MUSE_MODEL_DIR"], o["LFM3_MODEL_DIR"], o["LFM3_DRAFT_DIR"]), ("/tmp/m", "/tmp/l", "/tmp/ld"))
        self.assertEqual((o["MUSE_BIN"], o["LFM3_BIN"]), ("/tmp/muse-bin", "/tmp/lfm3-bin"))
        # bad variants are refused
        for var, val in (("MUSE_VARIANT", "bogus"), ("LFM3_VARIANT", "bogus")):
            r = env_query("echo unreachable", **{var: val})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(f"bad {var}={val}", r.stderr)
            self.assertNotIn("unreachable", r.stdout)

    def test_pid_and_memory_helpers(self):
        with tempfile.TemporaryDirectory() as h:
            r = subprocess.run(["bash", "-c", f"""
set -euo pipefail
source {ROOT / 'bin/env.sh'}
sleep 30 &
p=$!
record_pid demo "$p"
echo "live=$(live_pid demo)"
echo "mem=$(mem_avail_mib)"
echo "$p" > {h}/livepid
"""], capture_output=True, text=True, env=base_env(LOG_DIR=h))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertRegex(r.stdout, r"live=\d+")
            live = r.stdout.split("live=")[1].split()[0]
            pid = int((Path(h) / "livepid").read_text().strip())
            self.assertEqual(int(live), pid)
            mem = int(r.stdout.split("mem=")[1].strip())
            self.assertGreater(mem, 0)
            # stale record: same PID, wrong start time -> not ours
            (Path(h) / "demo.pid").write_text(f"{pid} 1\n")
            r2 = subprocess.run(["bash", "-c", f"source {ROOT / 'bin/env.sh'}; echo \"live=$(live_pid demo)\""],
                                capture_output=True, text=True, env=base_env(LOG_DIR=h))
            self.assertEqual(r2.stdout.strip(), "live=")
            # bare PID (no start time) -> not ours
            (Path(h) / "demo.pid").write_text(f"{pid}\n")
            r3 = subprocess.run(["bash", "-c", f"source {ROOT / 'bin/env.sh'}; echo \"live=$(live_pid demo)\""],
                                capture_output=True, text=True, env=base_env(LOG_DIR=h))
            self.assertEqual(r3.stdout.strip(), "live=")
            subprocess.run(["kill", "-TERM", str(pid)], capture_output=True)

    def test_no_secrets_or_private_paths(self):
        bad_lower = ("cruzspark", "spark-724a", "/users/", "/home/cruzspark", "172.23.", "192.168.",
                     "dark matter", "rexl3-dev", "@gmail.com")
        scanned = 0
        for f in ROOT.rglob("*"):
            if not f.is_file() or f.name == "test_offline.py" or ".git" in f.parts:
                continue
            if f.suffix not in (".sh", ".py", ".md", ".yaml", ".yml", ".json", ".txt") and f.name not in ("LICENSE", ".gitignore", ".gitattributes"):
                continue
            t = f.read_text(errors="ignore")
            low = t.lower()
            scanned += 1
            for bad in bad_lower:
                self.assertNotIn(bad, low, f"{f}: {bad}")
            for pat in (r"\bdml\b", r"\bqad\b"):
                self.assertNotRegex(low, pat, f"{f}: {pat}")
            # no 64-hex secrets (results/*.json may record binary sha256 hashes; ban api_key tokens there)
            if f.suffix == ".json":
                self.assertNotRegex(t, r'api_key"\s*:\s*"[0-9a-f]{32,}', f"{f}: api_key token")
            else:
                self.assertNotRegex(t, r"\b[0-9a-f]{64}\b", f"{f}: 64-hex token")
            self.assertNotRegex(t, r"hf_[A-Za-z0-9]{20,}", f"{f}: HF token")
        self.assertGreater(scanned, 15)


def stub_bin(port, delay):
    """A fake rexl3-serve binary: answers --version instantly, otherwise runs the stub HTTP server."""
    return ('#!/usr/bin/env bash\n'
            'if [[ "${1:-}" == "--version" ]]; then\n'
            '  echo "version 0.1.5"\n'
            '  echo "commit stub"\n'
            '  echo "cuda_arch sm_121"\n'
            '  echo "kernel_hash 0123456789abcdef"\n'
            '  exit 0\n'
            'fi\n'
            'exec python3 %s %d %d\n' % (ROOT / "tests/stub_server.py", port, delay))


class _Home:
    """A throwaway TWOMODEL_HOME with stub binaries and pack directories."""

    def __init__(self, h, muse_cmd=None, lfm3_cmd=None, muse_delay=2, lfm3_delay=2):
        self.h = Path(h)
        self.mp, self.lp = free_port(), free_port()
        (self.h / "bin").mkdir(parents=True)
        self.muse_bin = self.h / "bin/rexl3-serve-muse"
        self.lfm3_bin = self.h / "bin/rexl3-serve-lfm3"
        self.muse_bin.write_text(muse_cmd or stub_bin(self.mp, muse_delay))
        self.lfm3_bin.write_text(lfm3_cmd or stub_bin(self.lp, lfm3_delay))
        self.muse_bin.chmod(0o755)
        self.lfm3_bin.chmod(0o755)
        for d in ("muse-model", "muse-draft", "lfm3-model", "lfm3-draft"):
            (self.h / d).mkdir(parents=True)
            (self.h / d / "config.json").write_text("{}")

    def env(self, **extra):
        e = base_env(TWOMODEL_HOME=str(self.h), MUSE_PORT=str(self.mp), LFM3_PORT=str(self.lp),
                     MUSE_BIN=str(self.muse_bin), LFM3_BIN=str(self.lfm3_bin),
                     MUSE_MODEL_DIR=str(self.h / "muse-model"), MUSE_DRAFT_DIR=str(self.h / "muse-draft"),
                     LFM3_MODEL_DIR=str(self.h / "lfm3-model"), LFM3_DRAFT_DIR=str(self.h / "lfm3-draft"),
                     MEM_FLOOR_MIB="1", MUSE_NEED_MIB="1", HOST="127.0.0.1",
                     UP_WAIT_TRIES="30", UP_WAIT_SLEEP="1")
        e.update(extra)
        return e

    def run(self, *args, **kw):
        env = kw.pop("env", None) or self.env()
        return subprocess.run(["bash", *args], capture_output=True, text=True, env=env, timeout=180, **kw)


class Lifecycle(unittest.TestCase):
    """Run the real bin/up.sh, status.sh, run_all.sh preflight and down.sh against stub servers that take a
    few seconds to start (port refuses connections at first), like the real ones."""

    def test_up_status_runall_down_with_slow_servers(self):
        if subprocess.run(["bash", "-c", "command -v curl"], capture_output=True).returncode:
            self.skipTest("curl not installed")
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h)
            pargs = lambda *a, **k: home.run(*a, **k)
            try:
                up = pargs(str(ROOT / "bin/up.sh"))
                self.assertEqual(up.returncode, 0, up.stderr[-2000:])
                self.assertIn("both servers ready", up.stderr)
                self.assertIn("Muse Glimmer 1.5", up.stderr)
                st = pargs(str(ROOT / "bin/status.sh"))
                self.assertIn(f":{home.mp}  health=200 models=200", st.stdout)
                self.assertIn(f":{home.lp}  health=200 models=200", st.stdout)
                self.assertIn("MemAvailable", st.stdout)
                self.assertIn("muse binary:", st.stdout)
                self.assertIn("lfm3 binary:", st.stdout)
                # tests/run_all.sh preflight passes against live servers: an unknown suite name fails after
                # preflight, not with "servers not ready".
                pre = pargs(str(ROOT / "tests/run_all.sh"), "bogus-suite")
                self.assertNotEqual(pre.returncode, 0)
                self.assertIn("unknown test bogus-suite", pre.stderr)
                self.assertNotIn("servers not ready", pre.stderr)
            finally:
                pargs(str(ROOT / "bin/down.sh"))
            st = pargs(str(ROOT / "bin/status.sh"))
            self.assertIn(f":{home.mp}  health=000 models=000", st.stdout)
            self.assertIn(f":{home.lp}  health=000 models=000", st.stdout)
            # run_all.sh must refuse to run against stopped servers instead of reporting test failures.
            ra = pargs(str(ROOT / "tests/run_all.sh"), "tools")
            self.assertNotEqual(ra.returncode, 0)
            self.assertRegex(ra.stderr, "servers not ready")


class Robustness(unittest.TestCase):
    """Failure paths: no orphaned servers, floor checked before the lead loads, PID reuse, guard."""

    def test_failed_muse_start_stops_lfm3(self):
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h, muse_cmd="#!/usr/bin/env bash\nsleep 1; echo boom >&2; exit 3\n", lfm3_delay=1)
            up = home.run(str(ROOT / "bin/up.sh"))
            self.assertNotEqual(up.returncode, 0)
            self.assertIn("stopping servers started by this run", up.stderr)
            self.assertFalse(listening(home.lp), "LFM3 left running after the Muse start failed")
            self.assertIn("boom", up.stderr)

    def test_floor_checked_before_muse_load(self):
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h, lfm3_delay=1)
            env = home.env(MUSE_NEED_MIB=str(10 ** 9))   # pretend the lead needs more than any machine has
            up = home.run(str(ROOT / "bin/up.sh"), env=env)
            self.assertNotEqual(up.returncode, 0)
            self.assertIn("Muse Glimmer 1.5 needs", up.stderr)
            self.assertFalse((home.h / "logs/muse.log").exists(), "Muse was started despite the floor check")
            self.assertFalse(listening(home.lp), "LFM3 left running after the floor check failed")

    def test_down_ignores_reused_pid(self):
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h)
            (home.h / "logs").mkdir()
            victim = subprocess.Popen(["sleep", "60"])
            ours = subprocess.Popen(["sleep", "60"])
            guard = subprocess.Popen(["sleep", "60"])
            try:
                start = proc_start(ours.pid)
                self.assertTrue(start)
                # A bare PID (no start-time proof) and a wrong start time both mean "not ours".
                (home.h / "logs/muse.pid").write_text(f"{victim.pid}\n")
                (home.h / "logs/lfm3.pid").write_text(f"{ours.pid} {start}\n")
                (home.h / "logs/guard.pid").write_text(f"{guard.pid} definitely-not-the-start-time\n")
                home.run(str(ROOT / "bin/down.sh"))
                self.assertIsNone(victim.poll(), "down.sh signalled a process it did not start")
                self.assertIsNone(guard.poll(), "down.sh signalled a guard process it did not start")
                ours.wait(timeout=10)   # the correctly recorded process is still stopped
            finally:
                for p in (victim, ours, guard):
                    p.kill()

    def test_down_from_guard_leaves_the_guard_alone(self):
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h)
            (home.h / "logs").mkdir()
            guard = subprocess.Popen(["sleep", "60"])
            try:
                (home.h / "logs/guard.pid").write_text(f"{guard.pid} {proc_start(guard.pid)}\n")
                home.run(str(ROOT / "bin/down.sh"), "--from-guard")
                self.assertIsNone(guard.poll(), "down.sh --from-guard stopped the guard itself")
            finally:
                guard.kill()

    def test_down_removes_pid_files(self):
        with tempfile.TemporaryDirectory() as h:
            home = _Home(h)
            (home.h / "logs").mkdir()
            (home.h / "logs/muse.pid").write_text("999999 1\n")
            home.run(str(ROOT / "bin/down.sh"))
            self.assertFalse((home.h / "logs/muse.pid").exists())


class ArgvCapture(unittest.TestCase):
    """The exact serve commands bin/up.sh launches: defaults, variant substitutions, FP8 prefill env."""

    def _run(self, **extra):
        with tempfile.TemporaryDirectory() as h:
            cap = Path(h) / "cap"
            cap.mkdir()
            wrapper = ('#!/usr/bin/env bash\n'
                       'if [[ "${1:-}" == "--version" ]]; then echo "kernel_hash 0123456789abcdef"; exit 0; fi\n'
                       '{ printf \'%%s\\n\' "$@"; } > "$CAPTURE_DIR/$(basename "$0").argv"\n'
                       'printf \'FP8=%%s\\n\' "${REXL3_LFM3_FP8_PREFILL:-}" > "$CAPTURE_DIR/$(basename "$0").fp8"\n'
                       'exec python3 %s %d 1\n')
            home = _Home(h)
            home.muse_bin.write_text(wrapper % (ROOT / "tests/stub_server.py", home.mp))
            home.lfm3_bin.write_text(wrapper % (ROOT / "tests/stub_server.py", home.lp))
            home.muse_bin.chmod(0o755)
            home.lfm3_bin.chmod(0o755)
            env = home.env(CAPTURE_DIR=str(cap), **extra)
            try:
                up = home.run(str(ROOT / "bin/up.sh"), env=env)
                self.assertEqual(up.returncode, 0, up.stderr[-2000:])
                argv = {name: (cap / f"{name}.argv").read_text().splitlines() for name in ("rexl3-serve-muse", "rexl3-serve-lfm3")}
                fp8 = {name: (cap / f"{name}.fp8").read_text().strip() for name in ("rexl3-serve-muse", "rexl3-serve-lfm3")}
            finally:
                home.run(str(ROOT / "bin/down.sh"), env=env)
            return argv, fp8

    @staticmethod
    def _flag(argv, flag):
        i = argv.index(flag)
        return argv[i + 1]

    def test_default_serve_commands(self):
        argv, fp8 = self._run()
        muse, lfm3 = argv["rexl3-serve-muse"], argv["rexl3-serve-lfm3"]
        self.assertEqual(self._flag(muse, "--slots"), "4")
        self.assertEqual(self._flag(muse, "--max-model-len"), "262144")
        self.assertEqual(self._flag(muse, "--kv-dtype"), "q4")
        self.assertEqual(self._flag(muse, "--default-thinking"), "template")
        self.assertEqual(self._flag(muse, "--prefix-cache"), "on")
        self.assertEqual(self._flag(muse, "--request-timeout"), "3600")
        self.assertEqual(self._flag(muse, "--queue-timeout"), "3600")
        self.assertIn("--allow-unvalidated-pack", muse)
        self.assertEqual(self._flag(muse, "--served-model-name"), "Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw")
        self.assertTrue(self._flag(muse, "--draft").endswith("muse-draft"))
        self.assertEqual(self._flag(lfm3, "--slots"), "4")
        self.assertEqual(self._flag(lfm3, "--spec"), "auto")
        self.assertEqual(self._flag(lfm3, "--prefill-chunk"), "4096")
        self.assertEqual(self._flag(lfm3, "--prefix-cache"), "on")
        self.assertEqual(self._flag(lfm3, "--request-timeout"), "3600")
        self.assertEqual(self._flag(lfm3, "--queue-timeout"), "3600")
        self.assertIn("--allow-unvalidated-pack", lfm3)
        self.assertEqual(self._flag(lfm3, "--served-model-name"), "LFM3-1.7B-SAGE-REXL3-8.00bpw")
        self.assertTrue(self._flag(lfm3, "--draft").endswith("lfm3-draft"))
        for flag in ("--vision-cache-mib", "--image-preparation-workers", "--max-images-per-request"):
            self.assertNotIn(flag, lfm3, "vision flags must only be added for LFM3_VARIANT=vl-2b")
        self.assertEqual(fp8["rexl3-serve-lfm3"], "FP8=1")
        self.assertEqual(fp8["rexl3-serve-muse"], "FP8=", "the lead does not take the LFM3 FP8 prefill env")

    def test_vl2b_and_metamusil_serve_commands(self):
        argv, fp8 = self._run(MUSE_VARIANT="metamusil", LFM3_VARIANT="vl-2b", LFM3_FP8_PREFILL="0")
        muse, lfm3 = argv["rexl3-serve-muse"], argv["rexl3-serve-lfm3"]
        self.assertEqual(self._flag(muse, "--served-model-name"), "METAMUSIL-1.5-SAGE-REXL3-4.38bpw")
        self.assertEqual(self._flag(lfm3, "--served-model-name"), "LFM3-VL-2B-SAGE-REXL3-8.00bpw")
        self.assertEqual(self._flag(lfm3, "--vision-cache-mib"), "256")
        self.assertEqual(self._flag(lfm3, "--image-preparation-workers"), "4")
        self.assertEqual(self._flag(lfm3, "--max-images-per-request"), "4")
        self.assertEqual(fp8["rexl3-serve-lfm3"], "FP8=0")


class HermesInstall(unittest.TestCase):
    def test_install_writes_guidance_once_and_keeps_user_soul(self):
        with tempfile.TemporaryDirectory() as h:
            h = Path(h)
            hh = h / "hermes"
            hh.mkdir()
            (hh / "SOUL.md").write_text("My own identity text.\n")
            env = base_env(TWOMODEL_HOME=str(h), HERMES_HOME=str(hh), MUSE_PORT="9901", LFM3_PORT="9902", LFM3_SLOTS="6")
            for _ in range(2):
                r = subprocess.run(["bash", str(ROOT / "hermes/install.sh")], capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 0, r.stderr)
            soul = (hh / "SOUL.md").read_text()
            self.assertIn("My own identity text.", soul)
            self.assertEqual(soul.count("twomodels-onespark:delegation:begin"), 1)
            self.assertIn("terminal or execute_code tool", soul)
            cfg_text = (hh / "config.yaml").read_text()
            self.assertIn("http://127.0.0.1:9901/v1", cfg_text)
            self.assertIn("http://127.0.0.1:9902/v1", cfg_text)
            import yaml
            cfg = yaml.safe_load(cfg_text)
            self.assertEqual(cfg["delegation"]["max_concurrent_children"], 6)
            self.assertEqual(cfg["model"]["provider"], "muse-spark")
            self.assertIs(cfg["providers"]["lfm3-spark"]["models"]["LFM3-1.7B-SAGE-REXL3-8.00bpw"]["supports_vision"], False)
            self.assertEqual(cfg["agent"]["image_input_mode"], "text")
            self.assertTrue(list(hh.glob("config.yaml.bak-*")), "existing config.yaml must be backed up")

    def test_vl2b_install_sets_vision_and_model_names(self):
        with tempfile.TemporaryDirectory() as h:
            h = Path(h)
            hh = h / "hermes"
            env = base_env(TWOMODEL_HOME=str(h), HERMES_HOME=str(hh), LFM3_VARIANT="vl-2b")
            r = subprocess.run(["bash", str(ROOT / "hermes/install.sh")], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            import yaml
            cfg = yaml.safe_load((hh / "config.yaml").read_text())
            self.assertEqual(cfg["delegation"]["model"], "LFM3-VL-2B-SAGE-REXL3-8.00bpw")
            self.assertIn("LFM3-VL-2B-SAGE-REXL3-8.00bpw", cfg["providers"]["lfm3-spark"]["models"])
            self.assertIs(cfg["providers"]["lfm3-spark"]["models"]["LFM3-VL-2B-SAGE-REXL3-8.00bpw"]["supports_vision"], True)
            self.assertEqual(cfg["agent"]["image_input_mode"], "native")

    def test_metamusil_install_renames_the_lead(self):
        with tempfile.TemporaryDirectory() as h:
            h = Path(h)
            hh = h / "hermes"
            env = base_env(TWOMODEL_HOME=str(h), HERMES_HOME=str(hh), MUSE_VARIANT="metamusil")
            r = subprocess.run(["bash", str(ROOT / "hermes/install.sh")], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            import yaml
            cfg = yaml.safe_load((hh / "config.yaml").read_text())
            self.assertEqual(cfg["model"]["default"], "METAMUSIL-1.5-SAGE-REXL3-4.38bpw")
            self.assertIn("METAMUSIL-1.5-SAGE-REXL3-4.38bpw", cfg["providers"]["muse-spark"]["models"])
            self.assertEqual(cfg["delegation"]["model"], "LFM3-1.7B-SAGE-REXL3-8.00bpw")


class Hermes(unittest.TestCase):
    def cfg(self):
        import yaml
        return yaml.safe_load((ROOT / "hermes/config.yaml").read_text())

    def test_delegation_routes_to_lfm3(self):
        c = self.cfg()
        self.assertEqual(c["model"]["provider"], "muse-spark")
        self.assertEqual(c["delegation"]["provider"], "lfm3-spark")
        self.assertIn("muse-spark", c["providers"])
        self.assertIn("lfm3-spark", c["providers"])
        self.assertEqual(c["delegation"]["reasoning_effort"], "none")
        self.assertEqual(c["delegation"]["oneshot_max_children"], 0)
        self.assertIs(c["delegation"]["worktree_isolation"], True)
        self.assertIs(c["auxiliary"]["title_generation"]["enabled"], False)

    def test_ports_and_context_lengths(self):
        c = self.cfg()
        self.assertEqual(c["providers"]["muse-spark"]["api"], "http://127.0.0.1:8899/v1")
        self.assertEqual(c["providers"]["lfm3-spark"]["api"], "http://127.0.0.1:8898/v1")
        self.assertEqual(c["model"]["context_length"], 262144)
        self.assertEqual(c["providers"]["muse-spark"]["models"]["Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw"]["context_length"], 262144)
        self.assertEqual(c["providers"]["lfm3-spark"]["models"]["LFM3-1.7B-SAGE-REXL3-8.00bpw"]["context_length"], 128000)
        self.assertEqual(c["delegation"]["model"], "LFM3-1.7B-SAGE-REXL3-8.00bpw")
        self.assertEqual(c["model"]["default"], "Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw")

    def test_children_match_server_slots(self):
        d = env_defaults()
        self.assertEqual(self.cfg()["delegation"]["max_concurrent_children"], int(d["LFM3_SLOTS"]))

    def test_key_not_inline(self):
        t = (ROOT / "hermes/config.yaml").read_text()
        self.assertNotIn("api_key", t)
        self.assertNotIn("key_env", t)

    def test_fanout_fails_on_wrong_answer(self):
        t = (ROOT / "tests/hermes_fanout.sh").read_text()
        self.assertIn("sys.exit(0 if ok else 1)", t)
        self.assertIn("exit $bad", t)
        self.assertIn("child_correct == N", t)
        self.assertIn("muse.log", t)
        self.assertIn("lfm3.log", t)


class FanoutScorer(unittest.TestCase):
    def extractor(self):
        src = (ROOT / "tests/hermes_fanout.sh").read_text()
        body = src.split("<<'EOF'", 1)[1].split("\nEOF", 1)[0]
        start = body.index("def answer_value")
        end = body.index("\nsid =")
        ns = {"re": re}
        exec(body[start:end], ns)
        return ns["answer_value"]

    def test_real_replies(self):
        f = self.extractor()
        cases = [
            ("- **What I did**: Read the file `d4.txt` and used `awk`.\n- **What I found**: The sum of the last column is **3239**.\n"
             "- **Files accessed**: `/x/n4/d4.txt`\n- **Issues encountered**: None", "d4.txt", 3239),
            ('{"sum": 3114}', "d5.txt", 3114),
            ("3364", "d2.txt", 3364),
            ("The sum of the last column in `d4.txt` is **3239**.", "d4.txt", 3239),
            ("Total = 98 + 99 + 100 + 1653 = 2950\n\n**2950**", "d1.txt", 2950),
            ("I could not read d6.txt.", "d6.txt", None),
            # worked sums with intermediate subtotals: the answer is the final value, not the first subtotal
            ("- Lines 1-28: 18, 21, ..., 99 (arithmetic sequence, sum = 1638)\n- Line 29: 1\n"
             "Total sum = 1638 + 1 + 1616 = 3255\n\n3255", "d3.txt", 3255),
            ("Sum = 98 + 99 + 100 + (0 + ... + 57) = 297 + 1653 = 1950\n\n1950", "d1.txt", 1950),
            ("Total sum = 513 + 510 + 500 + 490 + 480 + 482 = 2475\n\n2475", "d10.txt", 2475),
        ]
        for text, fname, want in cases:
            self.assertEqual(f(text, fname), want, text[:60])


class PatchHermes(unittest.TestCase):
    """patch_hermes.sh must find Hermes when `hermes` is NOT on PATH (non-interactive shells), apply the fix
    once, and be a no-op on re-run."""

    def test_finds_launcher_off_path_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as h:
            h = Path(h)
            src = h / "hermes-agent"
            (src / "tools").mkdir(parents=True)
            (src / "tests/tools").mkdir(parents=True)
            patch = (ROOT / "hermes/patches/delegate-schema-retry-keeps-history.patch").read_text()
            subprocess.run(["git", "init", "-q", str(src)], check=True)
            ok = self._materialize(src, patch)
            if not ok:
                self.skipTest("could not rebuild pre-patch sources from the patch context")
            launcher = h / ".local/bin/hermes"
            launcher.parent.mkdir(parents=True)
            launcher.write_text(f"#!/bin/sh\necho 'Hermes Agent vtest'\necho 'Install directory: {src}'\n")
            launcher.chmod(0o755)
            env = {"HOME": str(h), "PATH": "/usr/bin:/bin"}   # no ~/.local/bin on PATH, no hermes
            r1 = subprocess.run(["bash", str(ROOT / "hermes/patch_hermes.sh")], capture_output=True, text=True, env=env)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertIn("Applied", r1.stdout)
            self.assertIn("conversation_history=_history", (src / "tools/delegate_tool_child_run.py").read_text())
            r2 = subprocess.run(["bash", str(ROOT / "hermes/patch_hermes.sh")], capture_output=True, text=True, env=env)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertIn("already has the schema-retry fix", r2.stdout)

    def _materialize(self, src, patch):
        for block in patch.split("diff --git ")[1:]:
            path = block.split(" b/", 1)[1].split("\n", 1)[0]
            old_lines = []
            for line in block.split("\n"):
                if line.startswith(("---", "+++", "index ", "@@")) or line.startswith("a/"):
                    continue
                if line.startswith("-") or line.startswith(" "):
                    old_lines.append(line[1:])
            (src / path).parent.mkdir(parents=True, exist_ok=True)
            (src / path).write_text("\n".join(old_lines) + "\n")
        subprocess.run(["git", "-C", str(src), "add", "-A"], check=True)
        chk = subprocess.run(["git", "-C", str(src), "apply", "--check", "--recount", "-"], input=patch, text=True, capture_output=True)
        return chk.returncode == 0


class Results(unittest.TestCase):
    def test_no_invented_numbers_in_readme(self):
        t = (ROOT / "README.md").read_text()
        measured = sorted((ROOT / "results").glob("measured-*.json"))
        if not measured:
            self.assertIn("PENDING_LIVE_RUN", t, "README must mark measured values as placeholders until results exist")
            self.assertIn("results/measured-2026-12-22.json", t)
        else:
            r = json.loads(measured[-1].read_text())
            self.assertNotIn("PENDING_LIVE_RUN", t, "results exist: replace README placeholders with measured values")
            for v in r.get("readme_strings", []):
                self.assertIn(v, t)
            self.assertEqual(r.get("hermes_routing_check", {}).get("cross_routed"), 0)
        self.assertTrue((ROOT / "hermes/patch_hermes.sh").exists())
        self.assertIn("patch_hermes.sh", t)

    def test_required_links_in_agents_and_readme(self):
        readme = (ROOT / "README.md").read_text()
        for url in ("https://github.com/REXL3/REXL3/pull/238", "https://github.com/REXL3/REXL3/pull/250",
                    "https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw",
                    "https://huggingface.co/vcruz305/METAMUSIL-1.5-SAGE-REXL3-4.38bpw",
                    "https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw"):
            self.assertIn(url, readme, url)
        self.assertIn("## Required repositories and model links", readme)
        self.assertIn("Follow @vic305 on X", readme)
        if (ROOT / "AGENTS.md").exists():   # AGENTS.md is a protected agent-instruction file
            a = (ROOT / "AGENTS.md").read_text()
            self.assertIn("## Required repositories and model links", a)
            self.assertIn("PR #238", a)
            self.assertIn("PR #250", a)
            self.assertIn("SAGE is our own mixed-precision quantization method for EXL3. The method is not published.", a)
            self.assertIn("python3 -m unittest discover -s tests", a)
            self.assertIn("bash tests/run_all.sh", a)
        lic = (ROOT / "LICENSE").read_text()
        self.assertIn("MIT License", lic)
        self.assertIn("Copyright (c) 2026 Victor Cruz (vcruz305)", lic)


if __name__ == "__main__":
    unittest.main()
