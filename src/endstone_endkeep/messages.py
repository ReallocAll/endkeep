from __future__ import annotations

import string
import tomllib
from importlib.resources import files
from pathlib import Path

import tomlkit


def fields(template):
    return {name for _, name, _, _ in string.Formatter().parse(template) if name is not None}


class Messages:
    def __init__(self, folder: Path | None = None, language="en_US", warn=lambda message: None):
        source = files("endstone_endkeep").joinpath("languages")
        self.default = tomllib.loads(source.joinpath("en_US.toml").read_text("utf-8"))
        self.language = language
        self.tables = {}
        if folder is None:
            return
        folder.mkdir(parents=True, exist_ok=True)
        for code in ("en_US", "zh_CN"):
            path = folder / f"{code}.toml"
            template = source.joinpath(path.name).read_text("utf-8")
            if not path.exists():
                path.write_text(template, "utf-8")
            else:
                try:
                    existing = tomlkit.parse(path.read_text("utf-8"))
                except (ValueError, tomlkit.exceptions.TOMLKitError):
                    continue
                missing = {k: v for k, v in tomllib.loads(template).items() if k not in existing}
                if missing:
                    existing.update(missing)
                    temp = path.with_suffix(".tmp")
                    temp.write_text(tomlkit.dumps(existing), "utf-8")
                    temp.replace(path)
        for path in folder.glob("*.toml"):
            try:
                table = tomllib.loads(path.read_text("utf-8"))
            except (ValueError, OSError) as exc:
                warn(f"{path.name}: {exc}")
                continue
            valid = {}
            for k, v in table.items():
                if k not in self.default:
                    continue
                try:
                    if isinstance(v, str) and fields(v) == fields(self.default[k]):
                        v.format(**dict.fromkeys(fields(v), ""))
                        valid[k] = v
                        continue
                except (ValueError, KeyError, IndexError, AttributeError):
                    pass
                warn(f"{path.name}: invalid translation for {k}")
            self.tables[path.stem.lower()] = valid

    def text(self, sender, key, **values):
        locale = (getattr(sender, "locale", "") or "").replace("-", "_").lower()
        table = self.tables.get(locale, self.tables.get(self.language.lower(), {}))
        return table.get(key, self.default[key]).format(**values)


_default = Messages()


def tr(plugin, sender, key, **values):
    return getattr(plugin, "messages", _default).text(sender, key, **values)
