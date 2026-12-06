"""Entry point for the standalone Windows distribution."""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time

VERSION = '1.1.0'


def configure_data_directory():
    local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    os.environ.setdefault('MAPLE_EXP_DATA_DIR', str(local / 'MapleExpTracker' / 'data'))


def self_test(report_path):
    """Exercise bundled DLLs, OCR models, assets and the real UI in isolation."""
    report = {'version': VERSION, 'frozen': bool(getattr(sys, 'frozen', False))}
    try:
        with tempfile.TemporaryDirectory(prefix='maple-exp-check-') as directory:
            os.environ['LOCALAPPDATA'] = directory
            os.environ['MAPLE_EXP_DATA_DIR'] = str(Path(directory) / 'data')
            import tkinter as tk
            import cv2
            import dxcam
            import mss
            import numpy as np
            import wave
            from PIL import Image, ImageDraw, ImageFont
            from experience_ocr import ExperienceOCR
            from image_assets import read_image
            from game_capture import GameCapture
            from app import App
            from orb import Orb
            from monster_portraits import name_ids
            from ui_midnight import percent_rates, level_up_minutes
            from ui_levelup_frames import animation_asset

            base = Path(__file__).parent
            for name in ('exp-anchor.png', 'level-anchor.png', 'monster-level-prefix.png',
                         'holy-symbol-anchor.png'):
                assert read_image(base / 'assets' / name) is not None, name
            with wave.open(str(base / 'assets/flower-reminder.wav'), 'rb') as sound:
                assert sound.getnframes() > 0
            with Image.open(base / 'assets/maple-exp-icon-v1.ico') as icon:
                icon.load()
            assert percent_rates(1000,50000,25) == (0.5,30)
            assert level_up_minutes(1000,50000,25) == 150
            report['percentage_and_eta'] = 'ok'
            assert GameCapture().anchor is not None
            with Image.open(animation_asset(base / 'assets/levelup-d-dynamic/orb-000.png')) as image:
                image.load()
            assert name_ids(), 'Missing monster catalog'
            report['assets'] = 'ok'
            image = Image.new('RGB', (360, 70), 'black')
            font = ImageFont.truetype(str(Path(os.environ['WINDIR']) / 'Fonts' / 'arial.ttf'), 42)
            ImageDraw.Draw(image).text((10, 5), '1234567', font=font, fill='white')
            ocr = ExperienceOCR()
            text, confidence = ocr.recognize_exp(np.asarray(image))
            assert text.strip() == '1234567', 'Synthetic OCR recognition failed'
            report['ocr'] = {'text': text, 'confidence': float(confidence)}
            with mss.MSS() as capture:
                assert len(capture.monitors) > 1, 'No display found'
            report['capture_imports'] = 'ok'
            root = tk.Tk()
            root.withdraw()
            backend = App(root)
            companion = Orb(root, backend)
            companion.toggle_panel()
            root.update()
            assert companion.midnight_panel.canvas.itemcget(companion.midnight_panel.eta_value,'text')
            assert hasattr(backend,'flower')
            report['flower_and_eta_ui'] = 'ok'
            # Exercise real Tk image ownership across hiding and recovery;
            # mocked canvas calls cannot detect deleted Tcl image names.
            import base64
            import gc
            panel = companion.midnight_panel
            png = base64.b64encode((base/'assets/holy-symbol-anchor.png').read_bytes()).decode('ascii')
            with Image.open(base/'assets/holy-symbol-anchor.png') as icon:
                width, height = icon.size
            reference = dict(png=png, box=(0,0,width,height), hud_box=(0,0,width,height), seconds=30, minutes=None)
            covered = dict(enabled=True,state='active',hud_reference=reference,seconds=29,minutes=None,
                           remaining_seconds=29)
            for _ in range(3):
                panel.paint_flower(covered, True)
                for elapsed in ('00:12', '00:13'):
                    panel.paint_flower(dict(enabled=True,state='waiting',absence_confirmed=True,
                                           last_ended_at=1,last_ended_elapsed_text=elapsed), True)
                    assert panel.canvas.itemcget(panel.flower_ended,'text') == elapsed
                gc.collect()
                panel.paint_flower(covered, True)
                assert panel.canvas.itemcget(panel.flower_icon,'state') == 'normal'
                assert panel.canvas.itemcget(panel.flower_icon,'image') in root.tk.call('image','names')
                panel.paint_flower(dict(enabled=True,state='active',hud_png=png), True)
                panel.paint_flower(dict(enabled=True,state='waiting'), False)
                gc.collect()
            panel.paint_flower(covered, True)
            report['flower_recovery_and_elapsed_ui'] = 'ok'
            prediction = dict(enabled=True, state='waiting', absence_confirmed=True,
                              last_ended_at=1, last_ended_elapsed_text='01:37',
                              next_application=dict(label='预计下次', text='00:20'))
            settle_until = time.monotonic()+.6
            while time.monotonic() < settle_until:
                root.update()
                time.sleep(.02)
            panel.paint_flower(prediction, True)
            root.update_idletasks()
            assert panel.canvas.itemcget(panel.flower_prediction, 'text') == '00:20'
            assert panel.canvas.itemcget(panel.flower_prediction, 'state') == 'normal'
            assert panel.canvas.bbox(panel.flower_prediction)[3] < panel.p(152)
            from PIL import ImageGrab
            import ctypes
            hwnd = ctypes.windll.user32.GetAncestor(panel.window.winfo_id(), 2)
            ImageGrab.grab(window=hwnd).crop((0, 0, panel.p(285), panel.p(215))).save(
                str(Path(report_path).with_name('cadence-ui.png')))
            panel.paint_flower(covered, True)
            assert panel.canvas.itemcget(panel.flower_prediction, 'state') == 'hidden'
            report['flower_next_application_ui'] = 'ok'
            for animation in (companion.ball_level, companion.panel_level):
                animation.reduced = False
                animation.play(from_level=64, to_level=65)
                deadline = time.monotonic() + 5
                while animation.frames_rendered < 3 and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.005)
                assert animation.frames_rendered >= 3, animation.diagnostics()
                assert not animation.last_error, animation.diagnostics()
                animation.finish()
            report['animation_playback'] = 'ok'
            companion.show_history()
            root.update()
            companion.show_combat()
            root.update()
            companion.show_multiscale()
            root.update()
            assert backend.write_status()
            assert backend.history.path.is_file()
            assert not backend.running, 'Self-test must not record the screen'
            report['ui_and_history'] = 'ok'
            companion.close()
            report['status'] = 'passed'
    except Exception as error:
        report.update(status='failed', error_type=type(error).__name__, error=str(error))
    Path(report_path).write_text(json.dumps(report, indent=2), encoding='utf-8')
    return 0 if report['status'] == 'passed' else 1


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test-report':
        return self_test(sys.argv[2])
    configure_data_directory()
    # Standalone releases never invoke the local development-review machinery.
    sys.argv.append('--no-startup-review')
    runpy.run_module('orb', run_name='__main__')
    return 0


if __name__ == '__main__':
    sys.exit(main())
