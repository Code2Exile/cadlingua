"""DeepLGlossaryManager against a stand-in for the DeepL account. No key, no network."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cadlingua import runtime  # noqa: E402
from cadlingua.engines import deepl_glossary_manager as module  # noqa: E402

NAME = "Glossary_ES-DE_Technical"


class FakeAccount:
    """The glossaries of a DeepL account: they outlive the process that created them."""

    def __init__(self, *names: str, fail: bool = False):
        self.glossaries = [SimpleNamespace(name=n, glossary_id=f"old-{i}", entries={"chapa": "alt"})
                           for i, n in enumerate(names)]
        self.fail, self.created, self.lists = fail, 0, 0

    def list_glossaries(self):
        self.lists += 1
        if self.fail:
            raise ConnectionError("DeepL not reachable")
        return list(self.glossaries)

    def create_glossary(self, name, source_lang, target_lang, entries):
        self.created += 1
        made = SimpleNamespace(name=name, glossary_id=f"new-{self.created}", entries=dict(entries),
                               langs=(source_lang, target_lang))
        self.glossaries.append(made)
        return made

    def delete_glossary(self, glossary_id):
        self.glossaries = [g for g in self.glossaries if g.glossary_id != glossary_id]


def _manager(monkeypatch, account, terms=None):
    monkeypatch.setattr(module, "make_client", lambda key: account)
    return module.DeepLGlossaryManager("fake", technical_glossaries=terms)


def test_creates_once_and_then_uses_the_cache(monkeypatch):
    account = FakeAccount()
    manager = _manager(monkeypatch, account, {"ES-DE": {"chapa": "Blech"}})
    assert manager.get_or_create_glossary("es", "de") == "new-1"
    assert manager.get_or_create_glossary("ES", "DE") == "new-1"
    assert (account.created, account.lists) == (1, 1)
    made = account.glossaries[0]
    assert (made.name, made.langs, made.entries) == (NAME, ("ES", "DE"), {"chapa": "Blech"})


def test_reuses_the_glossary_the_account_already_has(monkeypatch):
    account = FakeAccount("someone else's", NAME)
    assert _manager(monkeypatch, account, {"ES-DE": {"chapa": "Blech"}}).get_or_create_glossary("ES", "DE") == "old-1"
    assert account.created == 0


def test_no_terms_means_no_glossary(monkeypatch):
    account = FakeAccount()
    assert _manager(monkeypatch, account).get_or_create_glossary("ES", "DE") is None
    assert account.lists == 0, "without terms for the pair DeepL must not be called"
    assert _manager(monkeypatch, account, {"ES-DE": {}}).get_or_create_glossary("ES", "DE") is None
    assert account.created == 0


def test_a_deepl_error_does_not_stop_the_run(monkeypatch):
    manager = _manager(monkeypatch, FakeAccount(fail=True), {"ES-DE": {"chapa": "Blech"}})
    assert manager.get_or_create_glossary("ES", "DE") is None
    assert manager.update_glossary_terms("ES-DE", {"tornillo": "Schraube"}) is False


def test_delete_all_only_removes_its_own(monkeypatch):
    account = FakeAccount("someone else's", NAME)
    _manager(monkeypatch, account).delete_all_glossaries()
    assert [g.name for g in account.glossaries] == ["someone else's"]


def test_update_replaces_the_glossary(monkeypatch):
    account = FakeAccount()
    manager = _manager(monkeypatch, account, {"ES-DE": {"chapa": "Blech"}})
    manager.get_or_create_glossary("ES", "DE")
    assert manager.update_glossary_terms("ES-DE", {"tornillo": "Schraube"}) is True
    assert [g.entries for g in account.glossaries] == [{"chapa": "Blech", "tornillo": "Schraube"}]


def test_update_in_a_new_process_replaces_the_glossary_of_an_earlier_one(monkeypatch):
    """The cache starts empty in each process: the old glossary was found by name and kept, and the
    update still answered True with none of the new terms in DeepL."""
    account = FakeAccount(NAME)
    assert _manager(monkeypatch, account).update_glossary_terms("ES-DE", {"chapa": "Blech"}) is True
    assert [g.entries for g in account.glossaries] == [{"chapa": "Blech"}]


def test_the_ids_of_the_config_win_and_are_kept_on_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "make_client", lambda key: FakeAccount())
    cache = tmp_path / "glossary_ids.json"
    cache.write_text('{"ES-DE": "from-cache", "EN-DE": "kept"}', encoding="utf-8")
    config = {"deepl_api_key": "fake", "source_lang": "ES", "target_lang": "DE", "glossary_ids": {"ES-DE": "mine"}}
    expected = {"ES-DE": "mine", "EN-DE": "kept"}
    assert runtime.resolve_glossaries(config, cache) == expected
    assert runtime.load_json(cache, {}) == expected


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
