"""GLOSSARY_<SRC>_<TGT> works for any language pair (not only ES-DE / EN-DE)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import glossary_ids_from_env  # noqa: E402


def test_any_pair():
    env = {"GLOSSARY_ES_DE": "g1", "GLOSSARY_EN_FR": "g2", "GLOSSARY_IT_PL": " g3 ",
           "GLOSSARY_ES_DE_OLD": "x", "GLOSSARY_es_de": "y", "GLOSSARY_FR_NL": "", "OTHER": "z"}
    got = glossary_ids_from_env(env)
    assert got == {"ES-DE": "g1", "EN-FR": "g2", "IT-PL": "g3"}, got


if __name__ == "__main__":
    test_any_pair()
    print("config-glossaries: 1/1 passed.")
