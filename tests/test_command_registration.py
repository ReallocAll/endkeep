from endstone_endkeep.plugin import EndKeepPlugin


def test_backup_command_uses_each_enum_type_once() -> None:
    usages = EndKeepPlugin.commands["backup"]["usages"]

    assert usages == [
        "/backup (status|create|cancel|reload|confirm)<action: EndKeepBackupAction>",
        "/backup (list)<action: EndKeepListAction> [page: int]",
        "/backup (verify)<action: EndKeepVerifyAction> (deep)[mode: EndKeepVerifyMode]",
        "/backup (maintenance)<action: EndKeepMaintenanceAction> (full)[mode: EndKeepMaintenanceMode]",
        "/backup (delete|rollover)<action: EndKeepMutationAction> <snapshot: str>",
        "/backup (export)<action: EndKeepExportAction> <snapshot: str> "
        "(fast|balanced|compact)[profile: EndKeepRestoreProfile]",
    ]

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
        "EndKeepRestoreProfile",
    ):
        assert joined.count(enum_name) == 1
