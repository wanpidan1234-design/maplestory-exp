"""Reopening from the orb must retain the last panel position."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

import orb
import test_primary_rate_ui as fixtures
from ui_session import load_session


class PanelPositionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        for name, file in [('PREFS', 'orb.json'), ('SESSION', 'session.json')]:
            mock = patch.object(orb, name, self.folder/file)
            mock.start()
            self.addCleanup(mock.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.destroy_root)
        backend = fixtures.PrimaryRateUiTests().make_orb(value=7736, state='ready', observed=60)[0].backend
        backend.history.active = None
        backend.history.day_minutes = lambda day: []
        self.view = orb.Orb(self.root, backend)
        for timer in self.root.tk.call('after', 'info'):
            self.root.after_cancel(timer)
        self.view.restore_session()

    def destroy_root(self):
        for timer in self.root.tk.call('after', 'info'):
            self.root.after_cancel(timer)
        self.root.tk.call('destroy', '.')
        tk._default_root = None

    def click_ball(self):
        self.view.dragged = False
        self.view.drag_end(None)
        self.root.update_idletasks()

    def test_reopen_after_move_without_waiting_for_periodic_save(self):
        for simple in (False, True):
            with self.subTest(simple=simple):
                self.view.panel_simple.set(simple)
                self.click_ball()

                self.view.position(self.view.panel, 231, 147)
                self.click_ball()
                self.assertIsNone(self.view.panel)
                self.view.position(self.view.ball, 1200, 330)
                self.click_ball()
                self.assertEqual((self.view.panel.winfo_x(), self.view.panel.winfo_y()), (231, 147))
                self.click_ball()

    def test_missing_monitor_returns_panel_to_visible_area(self):
        main = dict(left=0, top=0, width=1920, height=1080, index=1)
        self.view.saved_session = dict(ui_windows=dict(windows=dict(panel=dict(x=-1800, y=120))))
        with patch.object(orb, 'get_monitors', return_value=[main]):
            self.click_ball()
        self.assertEqual(self.view.panel.winfo_x(), 0)
        self.assertEqual(self.view.panel.winfo_y(), 120)

    def test_closed_panel_survives_saved_session_reload_without_opening(self):
        self.click_ball()
        self.view.position(self.view.panel, 317, 183)
        self.view.hide_panel()
        self.view.save_session()
        saved = load_session(self.folder/'session.json')
        self.view.saved_session = saved
        self.view.restore_session(saved)
        self.assertIsNone(self.view.panel)
        self.click_ball()
        self.assertEqual((self.view.panel.winfo_x(), self.view.panel.winfo_y()), (317, 183))


if __name__ == '__main__':
    unittest.main()
