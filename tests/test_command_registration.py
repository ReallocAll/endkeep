from endstone_endkeep.plugin import EndKeepPlugin


def test_backup_command_uses_each_enum_type_once() -> None:
    usages = EndKeepPlugin.commands["backup"]["usages"]

    assert "/backup" in usages
    assert any("<snapshot: message>" in u for u in usages)
    assert any("[filter: message]" in u for u in usages)
    assert any("[name: message]" in u for u in usages)
    joined = "\n".join(usages)
    for enum_name in (
        "EndKeepBackupAction",
        "EndKeepListAction",
        "EndKeepVerifyAction",
        "EndKeepVerifyMode",
        "EndKeepMaintenanceAction",
        "EndKeepMaintenanceMode",
        "EndKeepMutationAction",
        "EndKeepExportAction",
        "EndKeepRename",
    ):
        assert joined.replace("]", ">").count(f": {enum_name}>") == 1
