from pathlib import Path

module = Path("dota_install.py")
source = module.read_text(encoding="utf-8")
if "def install_gsi_config_in_folder(" not in source:
    source += '''\n\n
def install_gsi_config_in_folder(folder: str | Path, config_text: str, filename: str = "gamestate_integration_dota2pro.cfg") -> Path:
    """Install GSI under a user-selected Dota folder, atomically and with a backup."""
    import os
    import shutil
    import tempfile
    from datetime import datetime, timezone

    base = Path(folder).expanduser().resolve()
    if not base.is_dir():
        raise ValueError("Выбранная папка не существует или не является папкой")
    if Path(filename).name != filename:
        raise ValueError("filename must be a plain file name")
    if not isinstance(config_text, str) or not config_text.strip():
        raise ValueError("config_text must be a non-empty string")

    if (base / "game" / "dota").is_dir():
        dota_root = base / "game" / "dota"
    elif (base / "dota").is_dir():
        dota_root = base / "dota"
    elif base.name.casefold() == "dota" and (base.parent.name.casefold() == "game" or (base / "cfg").is_dir()):
        dota_root = base
    elif base.name.casefold() == "cfg" and base.parent.name.casefold() == "dota":
        dota_root = base.parent
    else:
        raise ValueError("Не найдена папка game/dota или dota. Выберите корневую папку Dota 2 либо game/dota.")

    target = dota_root / "cfg" / "gamestate_integration"
    target.mkdir(parents=True, exist_ok=True)
    target = target.resolve()
    if not target.is_relative_to(dota_root.resolve()):
        raise ValueError("Путь GSI выходит за пределы выбранной установки Dota 2")
    path = target / filename
    encoded = config_text.encode("utf-8")
    if path.is_file() and path.read_bytes() == encoded:
        return path

    if path.is_file():
        backup = path.with_name(path.name + ".bak")
        if backup.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = path.with_name(path.name + f".{stamp}.bak")
        shutil.copy2(path, backup)

    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(target))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
    if path.read_bytes() != encoded:
        raise OSError("Проверка записанного файла GSI не пройдена")
    return path
'''

module.write_text(source, encoding="utf-8")

app = Path("app.py")
source = app.read_text(encoding="utf-8")
old_import = "from dota_install import discover_dota_install, install_gsi_config"
new_import = "from dota_install import discover_dota_install, install_gsi_config, install_gsi_config_in_folder"
if old_import in source:
    source = source.replace(old_import, new_import, 1)
start = source.find("    def configure_gsi_folder(self):\n")
end = source.find("\n    def _hero_from_internal", start)
if start < 0 or end < 0:
    raise SystemExit("GSI folder handler anchors not found; refusing an unsafe patch")
new_method = '''    def configure_gsi_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Выберите папку Dota 2 (корневую папку игры или game/dota)"
        )
        if not folder:
            return
        try:
            path = install_gsi_config_in_folder(folder, GSI_CONFIG)
            self.gsi_config_path = path
            if hasattr(self, "gsi_status"):
                self.gsi_status.setText("● GSI: конфигурация установлена и проверена")
            QMessageBox.information(
                self,
                "GSI настроен",
                "Конфигурация успешно записана и проверена:\\n\\n"
                + str(path)
                + "\\n\\nПолностью перезапустите Dota 2. Существующий файл при замене сохранён в резервной копии .bak.",
            )
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Не удалось настроить GSI", str(exc))
'''
source = source[:start] + new_method + source[end:]
app.write_text(source, encoding="utf-8")
print("Stage 52 GSI setup reliability patch applied")
