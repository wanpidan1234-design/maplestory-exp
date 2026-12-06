"""Exercise the native sound controls against the actual shared settings flow."""
import json
import tkinter as tk
from unittest.mock import Mock, patch

from app import App
from flower_service import FlowerService
from test_panel_simple import SimplePanelTests


class FlowerSoundUiTests(SimplePanelTests):
    def setUp(self):
        super().setUp()
        backend = self.orb.backend
        backend.root = self.root
        backend.flower = FlowerService(self.prefs.with_name('flower.json'))
        backend.flower.sound.play = Mock(return_value=True)
        self.addCleanup(backend.flower.close)
        backend.flower_enabled = tk.BooleanVar(self.root, value=True)
        backend.flower_music = tk.BooleanVar(self.root, value=False)
        backend.flower_ahead = tk.StringVar(self.root, value='20')
        backend.flower_sound_label = tk.StringVar(self.root)
        backend.save_flower_settings = lambda: App.save_flower_settings(backend)
        self.view.paint_flower_sound()

    def test_click_switch_persists_and_confirms_on_without_resetting_forecast(self):
        backend = self.orb.backend
        backend.flower.cadence.end(100)
        before = backend.flower.cadence.snapshot(110)
        self.view.controls['flower_sound'].invoke()
        self.assertTrue(backend.flower.music)
        self.assertEqual(self.view.sound_label.cget('text'), '花 Buff 声音：已开启')
        self.assertEqual(backend.flower_sound_label.get(), '花 Buff 声音：已开启')
        backend.flower.sound.play.assert_called_once_with(test=True)
        self.assertEqual(backend.flower.cadence.snapshot(110), before)
        self.assertTrue(json.loads(backend.flower.path.read_text(encoding='utf-8'))['music'])
        self.view.controls['flower_sound'].invoke()
        self.assertFalse(backend.flower.music)
        self.assertEqual(self.view.sound_label.cget('text'), '花 Buff 声音：已关闭')
        self.assertFalse(json.loads(backend.flower.path.read_text(encoding='utf-8'))['music'])
        backend.flower.sound.play.assert_called_once()

    def test_test_button_does_not_enable_muted_reminders(self):
        self.view.controls['flower_test'].invoke()
        self.orb.backend.flower.sound.play.assert_called_once_with(test=True)
        self.assertFalse(self.orb.backend.flower.music)
        self.assertEqual(self.view.sound_label.cget('text'), '花 Buff 声音：已关闭')

    def test_saved_choice_updates_from_settings_and_reports_pause_or_failure(self):
        backend = self.orb.backend
        backend.flower_music.set(True)
        backend.save_flower_settings()
        self.view.paint_flower_sound()
        self.assertEqual(self.view.controls['flower_sound'].cget('text'), '关闭')
        backend.running = False
        self.view.paint_flower_sound()
        self.assertIn('已暂停', self.view.sound_label.cget('text'))
        backend.running = True
        backend.flower.sound.error = '音乐播放失败'
        self.view.paint_flower_sound()
        self.assertIn('播放失败', self.view.sound_label.cget('text'))
        self.view.controls['flower_sound'].invoke()
        self.assertEqual(self.view.sound_label.cget('text'), '花 Buff 声音：已关闭')

    def test_simple_view_keeps_sound_and_every_efficiency_row_visible(self):
        self.toggle()
        self.assertTrue(self.view.sound_bar.winfo_ismapped())
        self.assertTrue(self.view.controls['flower_test'].winfo_ismapped())
        captions = [self.view.canvas.bbox(v['caption'])[3] for v in self.view.rate_progress.values()]
        self.assertLess(max(captions), self.view.sound_bar.winfo_y())
        self.assertLessEqual(self.view.sound_bar.winfo_y()+self.view.sound_bar.winfo_height(),
                             self.orb.panel.winfo_height())

    def test_save_failure_keeps_switch_and_label_off(self):
        backend = self.orb.backend
        with patch.object(backend.flower, 'configure', side_effect=OSError('read only')), \
                patch('app.messagebox.showerror'):
            self.view.controls['flower_sound'].invoke()
        self.assertFalse(backend.flower.music)
        self.assertFalse(backend.flower_music.get())
        self.assertEqual(self.view.sound_label.cget('text'), '花 Buff 声音：已关闭')
        backend.flower.sound.play.assert_not_called()

    def test_fixed_sound_bar_does_not_cover_last_scrollable_message(self):
        self.view.canvas.itemconfigure(self.view.detail,text='测试状态信息')
        self.view.canvas.yview_moveto(1)
        self.root.update()
        bottom = self.view.canvas.bbox(self.view.detail)[3]-self.view.canvas.canvasy(0)
        self.assertLess(bottom,self.view.sound_bar.winfo_y())
