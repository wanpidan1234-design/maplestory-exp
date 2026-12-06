"""Prepare compact release artwork without editing the source assets."""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import re
import shutil

from PIL import Image, ImageChops, ImageStat


def prepare_assets(source, destination, *, panel_fit=None, workers=2, profile='lossless'):
    """Verify PNG pixels, or WebP alpha and visible error in the small profile.

    Cover/contain panel playback always selects the original frame. Its legacy
    stretched DPI copies are therefore redundant; orb DPI copies remain useful.
    Callers must establish the panel fit used by the source being packaged.
    """
    source, destination = Path(source), Path(destination)
    if profile not in ('lossless', 'small'):
        raise ValueError(f'Unknown asset profile: {profile}')
    if destination.exists():
        raise ValueError('Release asset destination must be new')
    files = sorted(p for p in source.rglob('*') if p.is_file())
    destination.mkdir(parents=True)

    def copy(path):
        relative = path.relative_to(source)
        before = path.stat().st_size
        if (panel_fit in ('cover', 'contain') and
                relative.parent.as_posix() == 'levelup-d-dynamic' and
                path.name.startswith('panel-') and '@' in path.stem and
                path.suffix.lower() == '.png' and
                path.with_name(path.stem.split('@')[0] + '.png').is_file()):
            return before, 0, str(relative), False, None, False
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() != '.png':
            shutil.copy2(path, target)
            return before, before, None, False, None, False
        with Image.open(path) as original:
            if getattr(original, 'n_frames', 1) != 1:
                raise ValueError(f'Animated PNG requires separate handling: {path}')
            original.load()
            encoded = io.BytesIO()
            if profile == 'small' and relative.parent.as_posix() == 'levelup-d-dynamic':
                # Only decorative animation art is lossy. OCR templates, models,
                # app icons and other functional images keep their original path.
                original = original.convert('RGBA')
                resized = False
                if re.fullmatch(r'panel-(?:\d{3}|reduced)\.png', path.name) and original.width > 570:
                    # 1.5x logical panel artwork covers the desktop's 100/150%
                    # viewports, while avoiding decoding a 2x full-height frame.
                    original = original.resize((570, round(original.height * 570 / original.width)),
                                               Image.Resampling.LANCZOS)
                    resized = True
                original.save(encoded, format='WEBP', quality=90, method=4,
                              alpha_quality=100)
                data = encoded.getvalue()
                with Image.open(io.BytesIO(data)) as decoded:
                    decoded = decoded.convert('RGBA')
                    if (decoded.size != original.size or
                            decoded.getchannel('A').tobytes() != original.getchannel('A').tobytes()):
                        raise ValueError(f'WebP geometry/alpha verification failed: {path}')
                    # Alpha is exact, so foreground/background changes cancel;
                    # dark-composited error measures the visible RGB deviation.
                    background = Image.new('RGBA', original.size, '#152b40')
                    difference = ImageChops.difference(
                        Image.alpha_composite(background, original).convert('RGB'),
                        Image.alpha_composite(background, decoded).convert('RGB'))
                    rms = max(ImageStat.Stat(difference).rms)
                    if rms > 4:
                        raise ValueError(f'Animation compression error exceeds 4/255: {path}: {rms}')
                target = target.with_suffix('.webp')
                target.write_bytes(data)
                return before, len(data), None, False, rms, resized
            original.save(encoded, format='PNG', optimize=True)
            data = encoded.getvalue()
            with Image.open(io.BytesIO(data)) as decoded:
                if (decoded.size != original.size or
                        decoded.convert('RGBA').tobytes() != original.convert('RGBA').tobytes()):
                    raise ValueError(f'Lossless PNG verification failed: {path}')
            if len(data) < before:
                target.write_bytes(data)
            else:
                shutil.copy2(path, target)
        return before, target.stat().st_size, None, True, None, False

    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = list(executor.map(copy, files))
    return dict(source_bytes=sum(row[0] for row in results),
                output_bytes=sum(row[1] for row in results),
                profile=profile,
                pixel_verified_pngs=sum(row[3] for row in results),
                alpha_verified_webps=sum(row[4] is not None for row in results),
                resized_animation_frames=sum(row[5] for row in results),
                max_composited_channel_rms=max((row[4] for row in results if row[4] is not None), default=0),
                omitted_panel_dpi=[row[2] for row in results if row[2]])
