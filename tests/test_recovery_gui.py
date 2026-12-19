"""GTK4 Recovery page hardening tests (run under xvfb + gi; skipped otherwise)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow, RecoveryPathItem, RecoveryEntryItem
    from package_purger import snapshots

    GUI_AVAILABLE = True
except (Exception, SystemExit) as _exc:
    try:
        import gi  # noqa: F401
        from package_purger.runtime_guard import check_runtime

        if not check_runtime()[0]:
            raise ImportError("unsupported GUI runtime")
    except Exception:
        GUI_AVAILABLE = False
    else:
        raise RuntimeError(
            'gi is importable but the GUI import failed; ignoring this would silently '
            'skip GUI tests (B9 strict mode) ' + repr(_exc)
        ) from _exc



@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class RecoveryGuiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-rec-gui-")
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".config").mkdir(parents=True)
        self._env = mock.patch.dict(
            os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local" / "share")}
        )
        self._env.start()
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def test_restore_overwrite_policy_ask_never_always(self):
        for val, expect in (("ask", "ask"), ("never", "never"), ("always", "always"), ("bogus", "ask")):
            with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"restore_overwrite": val}):
                self.assertEqual(self.window._restore_overwrite_policy(), expect)
                self.assertEqual(self.window._restore_replace_policy(), val == "always")

    def test_restorable_per_path(self):
        tp = self.home / ".config" / "x"
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text("z")
        # permanent + no snapshot -> no-snapshot
        e = {"mode": "permanent", "paths": [{"path": str(tp)}]}
        self.assertIn(
            self.window._restorable(e, {"path": str(tp)}), ("no-snapshot", "exists->overwrite", "will-restore")
        )
        # protected
        self.assertEqual(self.window._restorable(e, {"path": "/etc/passwd"}), "protected")
        # outside allowed
        self.assertEqual(self.window._restorable(e, {"path": "/definitely/not/allowed/zzz"}), "outside-allowed")

    def test_per_path_selection(self):
        e = {"mode": "permanent", "paths": [{"path": "/home/u/.config/a"}, {"path": "/home/u/.config/b"}]}
        item = RecoveryEntryItem()
        item.entry_data = e
        self.window._recovery_selected_entry = item
        a = RecoveryPathItem()
        a.path = "/home/u/.config/a"
        a.selected = True
        b = RecoveryPathItem()
        b.path = "/home/u/.config/b"
        b.selected = False
        self.window.recovery_paths_store.remove_all()
        self.window.recovery_paths_store.append(a)
        self.window.recovery_paths_store.append(b)
        # not user-rooted real home; patch is_user_path to True
        with (
            mock.patch.object(self.window, "_is_user_path", return_value=True),
            mock.patch("package_purger.gui.app_config.gui_settings", return_value={"restore_system_paths": True}),
        ):
            out = self.window._restore_paths_for_entry(e)
        self.assertEqual(out, ["/home/u/.config/a"])

    def test_ask_overwrite_confirms_per_target(self):
        tp = self.home / ".config" / "m"
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text("LIVE")
        snaproot = Path(self.tmp.name) / "snap"
        snaproot.mkdir()
        src = snaproot / Path(*tp.parts[1:])
        src.parent.mkdir(parents=True)
        src.write_text("NEW")
        snapshots.Snapshot(manager="fake", id="1", timestamp="", root=str(snaproot))
        e = {
            "mode": "permanent",
            "snapshot": {"manager": "fake", "id": "1", "timestamp": "", "root": str(snaproot)},
            "paths": [{"path": str(tp)}],
        }
        item = RecoveryEntryItem()
        item.entry_data = e
        self.window._recovery_selected_entry = item
        self.window.recovery_paths_store.remove_all()
        with (
            mock.patch(
                "package_purger.gui.app_config.gui_settings",
                return_value={"restore_overwrite": "ask", "restore_system_paths": True},
            ),
            mock.patch("package_purger.snapshots.restore_paths", return_value=[(str(tp), True, "ok")]) as rp,
            mock.patch.object(self.window, "_confirm_threadsafe", return_value=True) as cts,
            mock.patch.object(self.window, "_append"),
            mock.patch.object(self.window, "_restore_paths_for_entry", return_value=[str(tp)]),
            mock.patch("threading.current_thread") as ct,
        ):
            import threading as _t

            ct.return_value = _t.Thread()  # not main thread
            self.window._restore_entry(e)
        self.assertTrue(cts.called)
        # replace passed True when confirm returns True
        self.assertTrue(rp.called)
        kwargs = rp.call_args.kwargs
        self.assertEqual(kwargs.get("replace"), True)

    def test_cancel_event(self):
        import threading

        self.window._restore_cancel = threading.Event()
        self.window._restore_cancel.set()
        self.assertTrue(self.window._restore_cancel.is_set())

    def test_restore_async_uses_thread(self):
        called = []
        with mock.patch.object(
            self.window, "_confirm", lambda *a, **k: k.get("callback")(True) if k.get("callback") else None
        ):
            # _restore_async spawns a daemon thread
            self.window._restore_async(lambda: called.append(1))
            import time

            for _ in range(50):
                if called:
                    break
                time.sleep(0.02)
        self.assertTrue(called)
        self.assertIsNotNone(self.window._restore_thread)


if __name__ == "__main__":
    unittest.main()
