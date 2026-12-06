"""Small, private desktop session persisted independently of game history."""
import json
import math


def panel_position(saved):
    info = (saved or {}).get('ui_windows', {}).get('windows', {}).get('panel', {})
    values = (info.get('x'), info.get('y'))
    if all(type(value) is int and abs(value) <= 100000 for value in values):
        return values
    return None


def load_session(path):
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        ui = saved['ui_windows']
        alpha = ui['orb_alpha']
        if not isinstance(alpha, (int, float)) or not math.isfinite(alpha):
            return None
        if not .45 <= alpha <= 1 or type(ui['running']) is not bool:
            return None
        windows = ui['windows']
        if not windows['orb'].get('exists'):
            return None
        for info in windows.values():
            if not isinstance(info, dict):
                return None
            if info.get('exists'):
                if info.get('state') not in ('normal', 'iconic', 'zoomed', 'withdrawn'):
                    return None
                for key in ('x', 'y', 'width', 'height'):
                    if type(info[key]) is not int or abs(info[key]) > 100000:
                        return None
                if min(info['width'], info['height']) < 2:
                    return None
        return saved
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def write_session(path, ui, previous=None):
    # Timestamps are deliberately excluded: unchanged layouts do not write disk.
    ui = {key: value for key, value in ui.items() if key != 'captured_at'}
    ui['windows'] = {name: dict(info) for name, info in ui['windows'].items()}
    for name, info in ui['windows'].items():
        old = (previous or {}).get('ui_windows', {}).get('windows', {}).get(name, {})
        # A folded panel is destroyed. Retain its position separately from its
        # existence so a later click restores it without reopening at startup.
        if name == 'panel' and not info.get('exists') and panel_position(previous):
            info.update(x=old['x'], y=old['y'])
        # Windows reports sentinel coordinates while minimized. Keep the last
        # normal rectangle so restoring the taskbar window remains useful.
        if info.get('state') == 'iconic' and old.get('exists'):
            for key in ('x', 'y', 'width', 'height', 'geometry'):
                if key in old:
                    info[key] = old[key]
    saved = dict(version=1, ui_windows=ui)
    if saved != previous:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)
    return saved
