"""relax_systemd_units toggle (Settings -> Safety)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config as app_config
from package_purger import paths

SYS = Path("/etc/systemd/system")


class TestRelaxSystemd(unittest.TestCase):
    def setUp(self):
        paths.set_relax_systemd_units(False)

    def tearDown(self):
        paths.set_relax_systemd_units(False)

    def test_default_off_blocks_whole_systemd_subtree(self):
        self.assertTrue(paths.is_protected(Path("/etc/systemd")))
        self.assertTrue(paths.is_protected(SYS))
        self.assertTrue(paths.is_protected(SYS / "foo.service"))
        self.assertTrue(paths.is_protected(SYS / "multi-user.target.wants" / "foo.service"))

    def test_relaxed_allows_only_top_level_unit_files(self):
        paths.set_relax_systemd_units(True)
        self.assertTrue(paths.relax_systemd_units())
        # orphaned unit file inside /etc/systemd/system -> releasable
        self.assertFalse(paths.is_protected(SYS / "foo.service"))
        self.assertFalse(paths.is_protected(SYS / "foo.socket"))
        self.assertFalse(paths.is_protected(SYS / "foo.timer"))
        # still protected
        self.assertTrue(paths.is_protected(Path("/etc/systemd")))
        self.assertTrue(paths.is_protected(SYS))
        self.assertTrue(paths.is_protected(SYS / "foo.service.d"))
        self.assertTrue(paths.is_protected(SYS / "foo.service.d" / "x.conf"))
        self.assertTrue(paths.is_protected(SYS / "multi-user.target.wants" / "foo.service"))
        self.assertTrue(paths.is_protected(SYS / "basic.target.requires" / "x"))
        self.assertTrue(paths.is_protected(SYS / "foo.masked"))
        self.assertTrue(paths.is_protected(SYS / "scripts" / "foo"))
        self.assertTrue(paths.is_protected(SYS / "sub" / "foo.service"))
        self.assertTrue(paths.is_protected(Path("/etc/systemd/system.conf.d") / "x.conf"))
        self.assertTrue(paths.is_protected(Path("/etc/systemd/user/foo.service")))
        self.assertTrue(paths.is_protected(Path("/etc/systemd/journald.conf")))
        # unrelated protected roots unaffected
        self.assertTrue(paths.is_protected(Path("/etc/ssh/sshd_config")))
        self.assertTrue(paths.is_protected(Path("/var/lib/pacman/db")))

    def test_config_default_and_clamp(self):
        self.assertEqual(app_config.DEFAULT_GUI_SETTINGS["relax_systemd_units"], False)
        self.assertTrue(app_config._clamp_gui_settings({"relax_systemd_units": True})["relax_systemd_units"])
        self.assertFalse(app_config._clamp_gui_settings({"relax_systemd_units": 0})["relax_systemd_units"])
        self.assertFalse(app_config._clamp_gui_settings({})["relax_systemd_units"])


if __name__ == "__main__":
    unittest.main()
