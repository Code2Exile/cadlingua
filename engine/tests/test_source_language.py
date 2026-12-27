"""The language guessed for a label does not depend on its capitals: drawings are lettered in capitals."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua.engines.dxf_translator import DWGDXFTranslator  # noqa: E402

SPANISH = ["TUBERÍA ELÉCTRICA", "BOMBA CENTRÍFUGA", "CUBIERTA INCLINADA", "CABLE COBRE DESNUDO",
           "MOTOR ELÉCTRICO TRIFÁSICO"]                                       # were taken for English
ENGLISH = ["EARTH CONNECTION", "EMERGENCY EXIT"]                              # were taken for Spanish
# Were taken for the other language; now no language is claimed and DeepL detects it.
UNDECIDED = ["DETALLE CONSTRUCTIVO", "ELECTRICAL PIPE", "ELECTRICAL PANEL"]


@pytest.mark.parametrize("text, language", [(t, "ES") for t in SPANISH] + [(t, "EN") for t in ENGLISH]
                         + [(t, None) for t in UNDECIDED])
def test_capitals_do_not_change_the_language(text, language):
    engine = DWGDXFTranslator({"deepl_api_key": "x", "target_lang": "DE", "use_glossaries": False})
    assert (engine._detect_source_lang(text), engine._detect_source_lang(text.lower())) == (language, language)
