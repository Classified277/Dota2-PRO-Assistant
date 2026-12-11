import tempfile
import unittest
from pathlib import Path

from dota_install import install_gsi_config_in_folder


class GsiSetupStage52Tests(unittest.TestCase):
    def test_accepts_dota_install_root_and_writes_verified_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Dota 2 beta"
            (root / "game" / "dota").mkdir(parents=True)
            path = install_gsi_config_in_folder(root, '"Dota2PROAssistant" {}')
            self.assertEqual(path.read_text(encoding="utf-8"), '"Dota2PROAssistant" {}')
            self.assertTrue(path.is_file())

    def test_accepts_game_dota_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            dota = Path(tmp) / "game" / "dota"
            dota.mkdir(parents=True)
            path = install_gsi_config_in_folder(dota, '"Dota2PROAssistant" {}')
            self.assertEqual(path.parent.name, "gamestate_integration")

    def test_existing_config_is_backed_up_before_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Dota 2 beta"
            dota = root / "game" / "dota"
            (dota / "cfg" / "gamestate_integration").mkdir(parents=True)
            path = dota / "cfg" / "gamestate_integration" / "gamestate_integration_dota2pro.cfg"
            path.write_text("old config", encoding="utf-8")
            install_gsi_config_in_folder(root, "new config")
            self.assertEqual(path.read_text(encoding="utf-8"), "new config")
            self.assertEqual(path.with_name(path.name + ".bak").read_text(encoding="utf-8"), "old config")

    def test_identical_config_is_idempotent_without_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Dota 2 beta"
            (root / "game" / "dota").mkdir(parents=True)
            first = install_gsi_config_in_folder(root, "same")
            second = install_gsi_config_in_folder(root, "same")
            self.assertEqual(first, second)
            self.assertFalse(first.with_name(first.name + ".bak").exists())

    def test_rejects_unrelated_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                install_gsi_config_in_folder(tmp, "config")

    def test_rejects_filename_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Dota 2 beta"
            (root / "game" / "dota").mkdir(parents=True)
            with self.assertRaises(ValueError):
                install_gsi_config_in_folder(root, "config", "../outside.cfg")


if __name__ == "__main__":
    unittest.main()
