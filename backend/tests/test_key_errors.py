"""Missing or rejected DeepL key: one clear line, in the CLI and in the web app.

A user who starts the real translation without DEEPL_API_KEY, or with a key DeepL rejects,
must get a single line that says what is missing and where to put it, never a traceback.
Runs directly (python backend/tests/test_key_errors.py) or via run_tests.py. No network.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(REPO / "engine"))

from cadlingua import keycheck  # noqa: E402


def _env_without_key(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("DEEPL_API_KEY", "ENGINE_MOCK", "ENGINE_DEMO", "AUTH_DEV")}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env


def _one_line(text: str) -> str:
    lines = [l for l in text.splitlines() if l.strip()]
    assert len(lines) == 1, f"expected exactly one line, got {len(lines)}:\n{text}"
    return lines[0]


def test_messages_say_what_and_where():
    for msg in (keycheck.MISSING, keycheck.REJECTED):
        assert "\n" not in msg
        assert "DEEPL_API_KEY" in msg and ".env" in msg, msg
    print("  [PASS] messages name DEEPL_API_KEY and .env, one line each")


def test_key_problem_classifies():
    import deepl

    class Rejecting:
        def get_usage(self):
            raise deepl.AuthorizationException("Authorization failure, check auth_key")

    class Offline:
        def get_usage(self):
            raise ConnectionError("no network")

    class Fine:
        def get_usage(self):
            return object()

    assert keycheck.key_problem("") == keycheck.MISSING
    assert keycheck.key_problem("   ") == keycheck.MISSING
    assert keycheck.key_problem("bad", client=Rejecting()) == keycheck.REJECTED
    assert keycheck.key_problem("k", client=Offline()) is None, "network errors must not block"
    assert keycheck.key_problem("k", client=Fine()) is None
    print("  [PASS] missing / rejected / offline / valid classified")


def test_web_without_key_exits_with_one_line():
    r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT,
                       env=_env_without_key(), capture_output=True, text=True, timeout=120)
    assert r.returncode != 0, "the web app must refuse to start without a key"
    line = _one_line(r.stderr)
    assert line == "ERROR: " + keycheck.MISSING, line
    print("  [PASS] web app without key: one line, no traceback")


def test_cli_without_key_prints_one_line():
    r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(REPO / "public_corpus" / "demo_piece_es.dxf"),
                        "--no-glossaries", "-o", os.devnull],
                       cwd=REPO / "engine", env=_env_without_key(), capture_output=True, text=True, timeout=120)
    assert r.returncode == 1, r.returncode
    line = _one_line(r.stderr)
    assert line == "ERROR: " + keycheck.MISSING, line
    print("  [PASS] CLI without key: one line, exit 1")


def test_cli_rejected_key_prints_one_line():
    from cadlingua import cli
    saved = cli.key_problem
    cli.key_problem = lambda key: keycheck.REJECTED
    err = io.StringIO()
    try:
        with redirect_stderr(err):
            rc = cli.main([str(REPO / "public_corpus" / "demo_piece_es.dxf"), "--api-key", "not-a-key",
                           "--no-glossaries", "-o", os.devnull])
    finally:
        cli.key_problem = saved
    assert rc == 1, rc
    assert _one_line(err.getvalue()) == "ERROR: " + keycheck.REJECTED
    print("  [PASS] CLI with rejected key: one line, exit 1")


def test_cli_demo_mode_runs_without_key():
    """The MISSING message promises ENGINE_DEMO=1; the CLI must keep that promise."""
    import tempfile
    import ezdxf
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "demo_out.dxf"
        r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(REPO / "public_corpus" / "demo_piece_es.dxf"),
                            "--target", "DE", "-o", str(out)],
                           cwd=REPO / "engine", env=_env_without_key(ENGINE_DEMO="1"),
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, (r.returncode, r.stderr[-400:])
        assert "Nothing is translated" in r.stderr, r.stderr[:300]
        texts = [e.dxf.text for e in ezdxf.readfile(str(out)).modelspace().query("TEXT")]
    assert any(t.startswith("[DE] ") for t in texts), texts
    assert "R5" in texts, texts          # dimensions stay verbatim
    assert '"demo": true' in r.stdout, r.stdout
    print(f"  [PASS] CLI with ENGINE_DEMO=1 and no key: exit 0, {len(texts)} TEXT entities, labels marked")


def test_cli_summary_reports_gaps():
    """README: the tool reports what it could not translate; the CLI summary must carry it too."""
    import json
    import tempfile
    expected = {  # demo_piece_es has one stacked tolerance; the AutoCAD table keeps its text in a *T block
        "demo_piece_es.dxf": ("gdt_lossy_count", 1),
        "ezdxf_mit/acad_table_simple.dxf": ("anonymous_block_text_count", 1),
    }
    with tempfile.TemporaryDirectory() as tmp:
        for name, (key, minimum) in expected.items():
            r = subprocess.run([sys.executable, "-m", "cadlingua.cli", str(REPO / "public_corpus" / name),
                                "--target", "DE", "-o", str(Path(tmp) / "o.dxf")],
                               cwd=REPO / "engine", env=_env_without_key(ENGINE_DEMO="1"),
                               capture_output=True, text=True, timeout=120)
            assert r.returncode == 0, (name, r.stderr[-300:])
            summary = json.loads(r.stdout)
            for k in ("proxy_entity_count", "anonymous_block_text_count", "gdt_lossy_count"):
                assert k in summary, (name, k, summary)
            assert summary[key] >= minimum, (name, key, summary)
    print("  [PASS] CLI summary carries proxy / anonymous-block / GD&T gap counters")


if __name__ == "__main__":
    import traceback
    tests = [test_messages_say_what_and_where, test_key_problem_classifies,
             test_web_without_key_exits_with_one_line, test_cli_without_key_prints_one_line,
             test_cli_rejected_key_prints_one_line, test_cli_demo_mode_runs_without_key,
             test_cli_summary_reports_gaps]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  [FAIL] {fn.__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"\nkey-errors: {len(tests) - failed}/{len(tests)} passed.")
    sys.exit(1 if failed else 0)
