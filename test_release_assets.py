import tempfile
from pathlib import Path
import unittest

from PIL import Image

from release_assets import prepare_assets


class ReleaseAssetTests(unittest.TestCase):
    def test_compaction_preserves_alpha_pixels_and_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.mkdir()
            image = Image.new('RGBA', (64, 64), (17, 23, 45, 0))
            image.putpixel((1, 2), (100, 200, 30, 127))
            path = source / 'frame.png'
            image.save(path, compress_level=0)
            original = path.read_bytes()
            (source / 'model.bin').write_bytes(b'unchanged model')
            target = Path(directory) / 'compact'
            report = prepare_assets(source, target)
            self.assertEqual(path.read_bytes(), original)
            with Image.open(target / 'frame.png') as result:
                self.assertEqual(result.tobytes(), image.tobytes())
            self.assertEqual((target / 'model.bin').read_bytes(), b'unchanged model')
            self.assertLess(report['output_bytes'], report['source_bytes'])
            self.assertEqual(report['pixel_verified_pngs'], 1)

    def test_only_redundant_panel_sizes_are_omitted(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            animation = source / 'levelup-d-dynamic'
            animation.mkdir(parents=True)
            for name in ('panel-000.png', 'panel-000@10x10.png',
                         'panel-001@10x10.png', 'orb-000@10x10.png'):
                Image.new('RGBA', (10, 10)).save(animation / name)
            compact = Path(directory) / 'compact'
            report = prepare_assets(source, compact, panel_fit='cover')
            names = {p.name for p in (compact / animation.name).iterdir()}
            self.assertEqual(names, {'panel-000.png', 'panel-001@10x10.png',
                                     'orb-000@10x10.png'})
            self.assertEqual(len(report['omitted_panel_dpi']), 1)
            legacy = Path(directory) / 'legacy'
            prepare_assets(source, legacy)
            self.assertEqual(len(list((legacy / animation.name).iterdir())), 4)

    def test_existing_destination_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                prepare_assets(Path(directory), Path(directory))

    def test_small_profile_only_changes_decorative_art_and_preserves_alpha(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            animation = source / 'levelup-d-dynamic'
            animation.mkdir(parents=True)
            original = Image.new('RGBA', (40, 40), (210, 110, 20, 0))
            for x in range(40):
                for y in range(40):
                    original.putpixel((x, y), (210, 110, 20, x * 6))
            original.save(animation / 'panel-000.png')
            original.save(source / 'exp-anchor.png')
            (source / 'model.onnx').write_bytes(b'original model')
            compact = Path(directory) / 'compact'
            report = prepare_assets(source, compact, profile='small')
            self.assertFalse((compact / animation.name / 'panel-000.png').exists())
            with Image.open(compact / animation.name / 'panel-000.webp') as result:
                self.assertEqual(result.getchannel('A').tobytes(), original.getchannel('A').tobytes())
            with Image.open(compact / 'exp-anchor.png') as result:
                self.assertEqual(result.tobytes(), original.tobytes())
            self.assertEqual((compact / 'model.onnx').read_bytes(), b'original model')
            self.assertEqual(report['alpha_verified_webps'], 1)

    def test_unknown_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                prepare_assets(directory, Path(directory) / 'new', profile='typo')


if __name__ == '__main__':
    unittest.main()
