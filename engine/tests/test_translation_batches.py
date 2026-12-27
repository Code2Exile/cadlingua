"""Each different text is sent once, up to 50 per call, and one bad text or call costs only its labels.

The real `deepl` client talks to a server on this machine, so the calls are the ones DeepL would get."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua.deepl_client import _CLIENT_CLS  # noqa: E402
from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402
from cadlingua.engines.translate_call import MAX_BATCH_BYTES  # noqa: E402


class _DeepL(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(body)
        texts = body["text"]
        status = self.server.status or (400 if len(texts) > 50 or any("RECHAZADO" in t for t in texts) else 200)
        answer = json.dumps({"translations": [{"text": f"[DE] {t}", "detected_source_language": "ES"} for t in texts]}
                            if status == 200 else {"message": "no"}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    httpd = HTTPServer(("127.0.0.1", 0), _DeepL)
    httpd.calls, httpd.status = [], None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _word(n):
    return "TUBERIA " + chr(65 + n // 26) + chr(65 + n % 26) + "XO"      # no digits: they would be shielded


def _translate(server, tmp_path, texts):
    doc = ezdxf.new("R2018")
    for i, text in enumerate(texts):
        doc.modelspace().add_text(text).set_placement((0, 10 * i))
    doc.saveas(tmp_path / "in.dxf")
    engine = DWGDXFTranslator({"deepl_api_key": "x", "source_lang": "ES", "target_lang": "DE",
                               "use_glossaries": False, "disable_langdetect": True})
    engine.translator = _CLIENT_CLS("x", server_url=f"http://127.0.0.1:{server.server_port}")
    engine.translate_document(tmp_path / "in.dxf", tmp_path / "out.dxf")
    return engine, [e.dxf.text for e in ezdxf.readfile(tmp_path / "out.dxf").modelspace()]


def test_each_text_is_sent_once_in_calls_of_fifty(server, tmp_path):
    texts = [_word(n) for n in range(60)] * 2
    engine, written = _translate(server, tmp_path, texts)
    assert written == [f"[DE] {t}" for t in texts]                       # every label its own answer
    assert engine.translated_count == 120
    assert [len(call["text"]) for call in server.calls] == [50, 10]


def test_a_rejected_text_does_not_cost_the_others_of_its_call(server, tmp_path):
    texts = [_word(0), "TEXTO RECHAZADO", _word(1)]
    engine, written = _translate(server, tmp_path, texts)
    assert written == [f"[DE] {_word(0)}", "TEXTO RECHAZADO", f"[DE] {_word(1)}"]
    assert [(r.state, r.reason) for r in engine.records if "RECHAZADO" in r.original] == [("failed", "translator_error")]


def test_a_refused_key_is_not_retried_text_by_text(server, tmp_path):
    server.status = 403
    with pytest.raises(RuntimeError, match="all 60 translatable"):
        _translate(server, tmp_path, [_word(n) for n in range(60)])
    assert len(server.calls) == 2 and not (tmp_path / "out.dxf").exists()


def test_texts_with_shielded_numbers_go_in_their_own_call(server, tmp_path):
    _, written = _translate(server, tmp_path, [_word(0), "CAUDAL 5 m3/h NOMINAL"])
    assert written == [f"[DE] {_word(0)}", "[DE] CAUDAL 5 m3/h NOMINAL"]
    assert [call.get("tag_handling") for call in server.calls] == [None, "xml"]


def test_a_call_stays_under_the_size_limit():
    requests = [(i, "Ñ" * 5000, []) for i in range(8)]                    # 30 kB each as JSON
    batches = list(DWGDXFTranslator._batches(requests, {}))
    assert [r for batch in batches for r in batch] == requests
    assert max(len(json.dumps([r[1] for r in batch])) for batch in batches) <= MAX_BATCH_BYTES
    assert [len(b) for b in DWGDXFTranslator._batches([(0, "A" * 200_000, []), (1, "B", [])], {})] == [1, 1]
