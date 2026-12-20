import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from endstone_endkeep.messages import Messages, fields
from endstone_endkeep.offline.cli import command_restore
from endstone_endkeep.repository.catalog import Catalog, restore_raw
from endstone_endkeep.repository.logicalize import Logicalizer
from endstone_endkeep.repository.mutation import SnapshotMutator
from endstone_endkeep.repository.reader import RepositoryReader
from endstone_endkeep.repository.retention import select_retention
from tests.standalone_fixture import add_raw


def test_translation_files(tmp_path):
    langs = Messages(tmp_path, warn=pytest.fail)
    en, zh = langs.tables["en_us"], langs.tables["zh_cn"]
    assert en.keys() == zh.keys()
    assert all(fields(en[k]) == fields(zh[k]) for k in en)
    assert langs.text(SimpleNamespace(locale="zh-CN"), "created", id="#7") == "已创建备份 #7。"
    path = tmp_path / "fr_FR.toml"
    path.write_text('create = "Créer"\n', encoding="utf-8")
    (tmp_path / "zh_CN.toml").write_text('create = "自定义"\n', encoding="utf-8")
    again = Messages(tmp_path, "fr_FR", pytest.fail)
    assert again.text(None, "create") == "Créer"
    assert again.text(None, "busy") == en["busy"]
    assert again.tables["zh_cn"]["create"] == "自定义"
    assert tomllib.loads(path.read_text("utf-8")) == {"create": "Créer"}


def test_catalog_across_worlds_and_pins(tmp_path: Path):
    storage = tmp_path / "backups"
    repo = storage / "repo"
    logic = Logicalizer(storage, compression_level=3, compression_threads=1)
    keys = []
    for i in range(5):
        key = f"20261006-12000{i}"
        keys.append(key)
        add_raw(storage, key, [(bytes([97 + i]), b"value")], str(i).encode())
        path = storage / "raw" / key
        if i % 2:
            (path / "level").rename(path / "Other")
            meta = path / "snapshot.json"
            data = json.loads(meta.read_text().replace('"level/', '"Other/'))
            data["world_name"] = "Other"
            data["annotation"] = {"creator": "user", "manual": True, "name": "Hello", "pinned": True}
            meta.write_text(json.dumps(data))
        raw = Catalog(repo).rows(logic.manifests.load_current(), persist=True)
        assert raw[-1]["number"] == i + 1
        restore_raw(path, tmp_path / f"raw-{i}")
        assert (tmp_path / f"raw-{i}" / "level.dat").read_text() == str(i)
        logic.logicalize(path)
    manifest = logic.manifests.load_current()
    catalog = Catalog(repo)
    assert catalog.pins == {keys[1], keys[3]}
    assert select_retention(manifest, keep_days=0, keep_last=1, pinned=catalog.pins).removed_snapshots == (
        keys[0],
        keys[2],
    )
    mutator = SnapshotMutator(logic.manifests, logic.objects)
    manifest = mutator.rollover(manifest, keys[-1])
    assert [n.snapshot for n in manifest.chain] == [keys[1], keys[3], keys[4]]
    for i in (1, 3, 4):
        assert list(RepositoryReader(logic.objects).iter_state(manifest, snapshot=keys[i])) == [
            (bytes([97 + i]), b"value")
        ]
        dest = tmp_path / f"restore-{i}"
        command_restore(repo, dest, keys[i])
        assert (dest / "level.dat").read_text() == str(i)
    manifest = mutator.delete(manifest, keys[3])
    rows = catalog.rows(manifest, persist=True)
    assert [r["number"] for r in rows] == [2, 5]
    catalog.edit(rows, "renumber", "all")
    rows = Catalog(repo).rows(manifest)
    assert [r["number"] for r in rows] == [1, 2]
    assert rows[0]["pinned"] and rows[0]["name"] == "Hello"


def test_upgrade_comments_and_defaults_are_idempotent(tmp_path):
    from endstone_endkeep.config import reconcile_config_file

    path = tmp_path / "config.toml"
    original = '# User note\nenabled = false\nnotes = """a\nenabled = true\nb"""\n[capture]\ntimes = ["03:15"]\n'
    path.write_text(original, encoding="utf-8")
    assert reconcile_config_file(path)
    contents = path.read_text("utf-8")
    settings = tomllib.loads(contents)
    assert "# User note" in contents and "# Exclude manual backups" in contents
    assert settings["enabled"] is False
    assert settings["notes"] == "a\nenabled = true\nb"
    assert settings["capture"]["times"] == ["03:15"]
    assert settings["capture"]["pin_manual"] and settings["commands"]["require_confirmation"]
    assert not reconcile_config_file(path)
    assert path.read_text("utf-8") == contents


def test_migrate_confirmation(tmp_path):
    from endstone_endkeep.config import reconcile_config_file

    path = tmp_path / "config.toml"
    path.write_text("[commands]\nconfirm_delete = false\n")
    assert reconcile_config_file(path)
    assert tomllib.loads(path.read_text())["commands"] == {"require_confirmation": False}
    assert not reconcile_config_file(path)
