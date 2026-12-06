import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ui_session import load_session, write_session
from web_restore_ui import restore_ui


def snapshot():
    return dict(captured_at=1, running=False, orb_alpha=.58, windows={
        'orb': dict(exists=True, visible=True, state='normal', x=-1100, y=100,
                    width=207, height=207)})


class SessionTests(unittest.TestCase):
    def test_roundtrip_and_unchanged_layout_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'session.json'
            saved = write_session(path, snapshot())
            self.assertEqual(load_session(path), saved)
            stamp = path.stat().st_mtime_ns
            ui = snapshot(); ui['captured_at'] = 999
            self.assertEqual(write_session(path, ui, saved), saved)
            self.assertEqual(path.stat().st_mtime_ns, stamp)

    def test_minimize_retains_last_position(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'session.json'
            saved = write_session(path, snapshot())
            ui = snapshot()
            ui['windows']['orb'].update(state='iconic', x=-32000, y=-32000, visible=False)
            result = write_session(path, ui, saved)
            self.assertEqual(result['ui_windows']['windows']['orb']['x'], -1100)
            self.assertEqual(load_session(path), result)

    def test_corrupt_and_incomplete_settings_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'session.json'
            self.assertIsNone(load_session(path))
            for data in ('{', '[]', '{}', '{"ui_windows": null}'):
                path.write_text(data, encoding='utf-8')
                self.assertIsNone(load_session(path))
            for key, value in [('orb_alpha', float('nan')), ('running', 'false')]:
                ui = snapshot(); ui[key] = value
                path.write_text(json.dumps(dict(ui_windows=ui)), encoding='utf-8')
                self.assertIsNone(load_session(path))

    @patch('web_restore_ui.get_monitors')
    def test_negative_monitor_position_preserved_and_missing_monitor_recovered(self, monitors):
        main = dict(left=0, top=0, width=1920, height=1080, index=1)
        left = dict(left=-1920, top=0, width=1920, height=1080, index=2)
        monitors.return_value = [main, left]
        orb = Mock()
        saved = dict(ui_windows=snapshot(), capture=dict(monitor=main))
        restore_ui(orb, saved)
        orb.position.assert_called_with(orb.ball, -1100, 100)
        monitors.return_value = [main]
        restore_ui(orb, saved)
        orb.position.assert_called_with(orb.ball, 0, 100)

    @patch('web_restore_ui.get_monitors')
    def test_auxiliary_windows_before_panel_and_minimized_settings(self, monitors):
        main = dict(left=0, top=0, width=1920, height=1080, index=1)
        monitors.return_value = [main]
        orb = Mock(); orb.panel = None
        orb.toggle_panel.side_effect = lambda: setattr(orb, 'panel', Mock())
        ui = snapshot()
        for name in ('history', 'combat', 'multiscale', 'settings', 'panel'):
            ui['windows'][name] = dict(ui['windows']['orb'], x=20)
        ui['windows']['settings'].update(state='iconic', visible=False)
        restore_ui(orb, dict(ui_windows=ui, capture=dict(monitor=main)))
        calls = [call[0] for call in orb.mock_calls]
        self.assertLess(calls.index('show_multiscale'), calls.index('toggle_panel'))
        orb.show_settings.assert_called_once()
        orb.root.iconify.assert_called_once()


if __name__ == '__main__':
    unittest.main()
