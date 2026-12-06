"""Native presentation toggles must not reset observations or lose controls."""
import json
from pathlib import Path
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from orb import Orb, rate_window_display
import test_primary_rate_ui as primary_fixture
from ui_midnight import MidnightPanel, SIMPLE_HEIGHT


class SimplePanelTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.prefs = Path(self.temp.name)/'orb.json'
        self.patch = patch('orb.PREFS', self.prefs)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.orb, self.snapshot = primary_fixture.PrimaryRateUiTests().make_orb(value=7736,state='ready',observed=60)
        o = self.orb
        o.root = self.root
        o.config = {}
        o.alpha = .58
        o.session_ready = False
        o.panel_simple = tk.BooleanVar(self.root, value=False)
        o.panel_level = o.panel_gains = None
        o.ball = tk.Toplevel(self.root)
        o.ball.withdraw()
        o.panel = tk.Toplevel(self.root)
        o.panel.overrideredirect(True)
        o.panel.geometry('+30+30')
        o.paint_minutes = Mock()
        o.review_view = SimpleNamespace(show_details=Mock())
        o.backend.toggle = Mock()
        o.backend.toggle_sampling = Mock()
        self.view = o.midnight_panel = MidnightPanel(o, o.panel, 1,
            dict(left=0,top=0,width=1920,height=1080,index=1))
        self.addCleanup(self.view.close)
        self.root.update_idletasks()
        self.view.paint(self.snapshot,rate_window_display)
        self.root.update()

    def toggle(self):
        self.view.simple_switch.invoke()
        self.root.update()

    def test_toggle_preserves_accounting_and_restores_full_size_and_scroll(self):
        tracker = self.orb.backend.tracker
        before = vars(tracker).copy()
        self.orb.panel.geometry('285x650')
        self.root.update_idletasks()
        self.view.canvas.yview_moveto(.3)
        scroll = self.view.canvas.yview()[0]
        self.toggle()
        self.assertTrue(self.orb.panel_simple.get())
        self.assertEqual(self.orb.panel.winfo_height(),SIMPLE_HEIGHT)
        self.assertEqual(self.view.canvas.yview()[0],0)
        self.assertEqual(self.view.canvas.itemcget(self.view.live_value,'text'),'7,736')
        self.assertEqual(vars(tracker),before)
        self.assertFalse(self.view.footer.winfo_ismapped())
        for item in self.view.inline_rates.values():
            self.assertNotEqual(self.view.canvas.itemcget(item,'state'),'hidden')
        self.assertFalse(self.view.controls['multiscale'].winfo_ismapped())
        self.toggle()
        self.assertEqual(self.orb.panel.winfo_height(),650)
        self.assertAlmostEqual(self.view.canvas.yview()[0],scroll,places=2)
        self.assertTrue(self.view.controls['multiscale'].winfo_ismapped())
        self.assertEqual(vars(tracker),before)

    def test_new_readings_and_pause_action_stay_live_while_details_are_hidden(self):
        self.toggle()
        self.snapshot['primary']['value'] = 8123
        self.snapshot['windows']['120']['value'] = 7956
        self.snapshot['windows']['300']['value'] = 8653
        self.snapshot['windows']['1800']['value'] = 7062
        self.orb.backend.running = False
        self.view.paint(self.snapshot,rate_window_display)
        self.assertEqual(self.view.canvas.itemcget(self.view.live_value,'text'),'8,123')
        self.assertIn('继续',self.view.controls['pause'].cget('text'))
        for seconds,value in ((120,'7,956'),(300,'8,653'),(1800,'7,062')):
            item = self.view.inline_rates[seconds]
            self.assertNotEqual(self.view.canvas.itemcget(item,'state'),'hidden')
            self.assertEqual(self.view.canvas.itemcget(item,'text'),value)
        self.assertEqual(self.view.canvas.itemcget(self.view.current_value,'state'),'hidden')
        self.assertFalse(self.view.scrollbar.winfo_ismapped())
        self.view._wheel(SimpleNamespace(delta=-120))
        self.assertEqual(self.view.canvas.yview()[0],0)

    def test_blocked_state_keeps_warning_and_full_view_recovery_action(self):
        self.toggle()
        self.orb.backend.tracker.blocked = True
        self.view.paint(self.snapshot,rate_window_display)
        self.assertEqual(self.view.controls['pause'].cget('text').strip(),'处理变化')
        self.assertEqual(self.view.canvas.itemcget(self.view.session_state,'text'),'需要确认')
        self.assertTrue(self.view.simple_switch.winfo_ismapped())
        self.toggle()
        self.assertTrue(self.view.controls['pause'].winfo_ismapped())

    def test_combat_expansion_survives_simplification_without_showing_hidden_controls(self):
        self.view.set_expanded(True)
        self.toggle()
        self.view.paint_combat()
        self.assertTrue(self.view.expanded)
        self.assertEqual(self.view.canvas.itemcget(self.view.control_items['combat_full'],'state'),'hidden')
        self.toggle()
        self.assertTrue(self.view.expanded)
        self.assertEqual(self.view.canvas.itemcget(self.view.control_items['combat_full'],'state'),'normal')

    def test_recreated_panel_uses_saved_mode_and_can_restore_previous_full_size(self):
        self.orb.panel.geometry('285x720')
        self.root.update_idletasks()
        self.toggle()
        saved = json.loads(self.prefs.read_text(encoding='utf-8'))
        self.assertTrue(saved['panel_simple'])
        self.assertEqual(saved['panel_full_size'],[285,720])
        self.view.close()
        self.view.canvas.destroy()
        self.orb.config = saved
        self.orb.panel_simple = tk.BooleanVar(self.root,value=saved['panel_simple'])
        self.view = self.orb.midnight_panel = MidnightPanel(self.orb,self.orb.panel,1,
            dict(left=0,top=0,width=1920,height=1080,index=1))
        self.addCleanup(self.view.close)
        self.root.update_idletasks()
        self.assertEqual(self.orb.panel.winfo_height(),SIMPLE_HEIGHT)
        self.toggle()
        self.assertEqual(self.orb.panel.winfo_height(),720)

    def test_flower_prediction_remains_visible_in_simple_mode(self):
        self.toggle()
        buff = dict(enabled=True,state='absent',last_ended_elapsed_text='00:20',
                    last_ended_at=1,next_application=dict(label='预计下次',text='01:30'))
        self.view.paint_flower(buff,True)
        self.assertEqual(self.view.canvas.itemcget(self.view.flower_prediction,'state'),'normal')
        self.assertEqual(self.view.canvas.itemcget(self.view.flower_prediction,'text'),'01:30')

    def test_status_change_while_simple_does_not_override_saved_full_height(self):
        self.orb.panel.geometry('285x650')
        self.root.update()
        self.toggle()
        self.orb.backend.tracker.blocked = True
        self.toggle()
        self.assertEqual(self.orb.panel.winfo_height(),650)


if __name__ == '__main__':
    unittest.main()
