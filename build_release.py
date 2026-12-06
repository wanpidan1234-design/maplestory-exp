"""Build a Windows x64 ZIP from committed public files only.

Run with the project venv after installing requirements-build.txt.
Build output remains ignored under dist/; untracked files are never bundled.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

from release_entry import VERSION
from release_assets import prepare_assets
from release_runtime import trim_tracker_runtime


def build(output, product='tracker', profile='lossless', native_site=None, seven_zip=None):
    if sys.platform != 'win32' or platform.machine().lower() not in ('amd64', 'x86_64'):
        raise SystemExit('Build this release with 64-bit Python on Windows x64.')
    root = Path(__file__).resolve().parent
    build_environment = os.environ.copy()
    if profile != 'ultra' and (native_site is not None or seven_zip is not None):
        raise ValueError('Native runtime and self-extractor options require --profile ultra')
    if profile == 'ultra':
        if native_site is None or seven_zip is None:
            raise ValueError('Ultra requires --native-site-packages and --seven-zip')
        native_site = Path(native_site).resolve()
        if not all((native_site / name).exists() for name in ('cv2', 'numpy', 'NATIVE_BUILD.json')):
            raise ValueError('Native site must contain verified cv2, numpy and NATIVE_BUILD.json')
        build_environment['PYTHONPATH'] = str(native_site)
    if product == 'quiz':
        from quiz_release_entry import VERSION as version
        name, title, entry = 'MapleQuizHelper', 'MapleStory Third Job Quiz Helper', 'quiz_release_entry.py'
        readme = 'docs/third-job-quiz.md'
    elif product == 'tracker':
        version, name, title, entry = VERSION, 'MapleExpTracker', 'MapleStory EXP Tracker', 'release_entry.py'
        readme = 'README.md'
    else:
        raise ValueError(f'Unknown product: {product}')
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    with tempfile.TemporaryDirectory(prefix='maple-release-', dir=output) as temporary:
        workspace = Path(temporary)
        archive = workspace / 'source.zip'
        subprocess.run(['git', 'archive', '--format=zip', '-o', str(archive), commit], cwd=root, check=True)
        source = workspace / 'source'
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(source)
        if profile in ('small', 'ultra') and (product != 'tracker' or
                'def animation_asset(' not in (source / 'ui_levelup_frames.py').read_text(encoding='utf-8')):
            raise RuntimeError('Small profile requires the WebP animation loader in the committed tracker source.')
        version_file = workspace / 'version.txt'
        version_info = (*map(int, version.split('.')), 0)
        version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version_info!r}, prodvers={version_info!r}, mask=0x3f,
                   flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', '{title}'),
    StringStruct('FileVersion', '{version}'),
    StringStruct('ProductName', '{title}'),
    StringStruct('ProductVersion', '{version}'),
    StringStruct('OriginalFilename', '{name}.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033,1200])])])
""", encoding='utf-8')
        # RapidOCR 1.2.3 loads these top-level modules by name from config.yaml.
        # Static import analysis and collecting model data alone cannot find them.
        ocr_path = importlib.metadata.distribution('rapidocr-onnxruntime').locate_file('rapidocr_onnxruntime')
        assets = source/'assets'
        if product == 'quiz':
            assets = workspace/'quiz-assets'
            assets.mkdir()
            for filename in ('third-job-quiz-cn.json', 'maple-exp-icon-v1.ico'):
                shutil.copyfile(source/'assets'/filename, assets/filename)
        else:
            # Refuse to discard DPI art if an older/different source switches
            # back to legacy stretched panel playback.
            orb_source = (source / 'orb.py').read_text(encoding='utf-8')
            panel_fit = 'cover' if (orb_source.count("panel_fit='cover'") == 2 and
                                    orb_source.count('LevelCelebration(') == 3) else None
            assets = workspace / 'compact-assets'
            asset_report = prepare_assets(source / 'assets', assets, panel_fit=panel_fit,
                                          profile='small' if profile == 'ultra' else profile)
            (output / 'asset-optimization.json').write_text(
                json.dumps(asset_report, indent=2), encoding='utf-8')
        command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
                   '--onedir', '--windowed', '--name', name,
                   '--distpath', str(workspace / 'bundle'),
                   '--workpath', str(workspace / 'work'), '--specpath', str(workspace),
                   '--paths', str(source),
                   '--paths', str(ocr_path),
                   '--hidden-import', 'ch_ppocr_v3_rec',
                   '--hidden-import', 'ch_ppocr_v3_det',
                   '--hidden-import', 'ch_ppocr_v2_cls',
                   '--collect-data', 'rapidocr_onnxruntime',
                   '--collect-binaries', 'onnxruntime',
                   '--add-data', f'{assets}:assets',
                   '--icon', str(source / 'assets/maple-exp-icon-v1.ico'),
                   '--version-file', str(version_file)]
        if product == 'tracker':
            command += ['--hidden-import', 'orb', '--collect-submodules', 'dxcam']
        if native_site is not None:
            command += ['--paths', str(native_site)]
        command.append(str(source/entry))
        subprocess.run(command, cwd=source, env=build_environment, check=True)
        app = workspace / 'bundle' / name
        if profile in ('small', 'ultra'):
            removed = trim_tracker_runtime(app)
            (output / 'runtime-optimization.json').write_text(json.dumps(removed, indent=2), encoding='utf-8')
        environment = {key: value for key, value in os.environ.items()
                       if not key.upper().startswith(('PYTHON', 'CONDA', 'VIRTUAL_ENV', 'MAPLE_EXP_'))}
        environment['PATH'] = str(Path(environment['WINDIR']) / 'System32')
        smoke_report = workspace / 'self-test.json'
        smoke = subprocess.run([str(app / f'{name}.exe'), '--self-test-report', str(smoke_report)],
                               cwd=workspace, env=environment, timeout=60,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(smoke_report.read_text(encoding='utf-8'))
        if smoke.returncode or result.get('status') != 'passed' or not result.get('frozen'):
            raise RuntimeError(f'Frozen runtime self-test failed: {result}')
        shutil.copyfile(source / readme, app / 'README.md')
        shutil.copyfile(source / 'assets/maple-exp-icon-v1.ico', app / 'maple-exp-icon-v1.ico')
        shutil.copyfile(smoke_report, output / 'self-test.json')
        licenses = app / 'THIRD_PARTY_LICENSES'
        licenses.mkdir()
        packages = {}
        for distribution in importlib.metadata.distributions():
            distribution_name = distribution.metadata['Name']
            if distribution_name.lower() in {'pip', 'setuptools', 'pyinstaller', 'pyinstaller-hooks-contrib', 'pefile', 'altgraph', 'pywin32-ctypes'}:
                continue
            packages[distribution_name] = distribution.version
            for item in distribution.files or []:
                is_notice = item.name.lower().startswith(('license', 'copying', 'notice'))
                in_metadata = any(part.endswith('.dist-info') for part in item.parts)
                if (is_notice or (in_metadata and 'licenses' in item.parts)) and item.suffix.lower() not in {'.py', '.pyc', '.pyo'}:
                    original = Path(distribution.locate_file(item))
                    if original.is_file():
                        target = licenses / distribution_name / str(item).replace('/', '__').replace('\\', '__')
                        target.parent.mkdir(exist_ok=True)
                        shutil.copyfile(original, target)
        python_license = Path(sys.base_prefix) / 'LICENSE.txt'
        if python_license.is_file():
            shutil.copyfile(python_license, licenses / 'Python-LICENSE.txt')
        if profile == 'ultra':
            shutil.copyfile(native_site / 'NATIVE_BUILD.json', app / 'NATIVE_BUILD.json')
            shutil.copyfile(Path(seven_zip).parent / 'License.txt', licenses / '7-Zip-LICENSE.txt')
        (app / 'BUILD.json').write_text(json.dumps(dict(version=version, product=product, profile=profile, commit=commit,
            python=platform.python_version(), platform='windows-x64', dependencies=packages),
            indent=2, sort_keys=True), encoding='utf-8')
        suffix = '-' + profile if profile in ('small', 'ultra') else ''
        destination = output / f'{name}-{version}{suffix}-windows-x64.zip'
        with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
            for path in sorted(app.rglob('*')):
                if path.is_file():
                    bundle.write(path, path.relative_to(app.parent))
        with destination.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if profile in ('small', 'ultra') and destination.stat().st_size >= 100_000_000:
            raise RuntimeError('Small package exceeds the 100 MB download budget.')
        checksums = f'{digest}  {destination.name}\n'
        if profile == 'ultra':
            from release_sfx import make_sfx
            from PyInstaller.utils.win32 import versioninfo
            sfx = make_sfx(app, destination.with_suffix('.exe'), seven_zip,
                           source / 'assets/maple-exp-icon-v1.ico',
                           version_info=versioninfo.load_version_info_from_text_file(str(version_file)))
            with sfx.open('rb') as stream:
                sfx_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            checksums += f'{sfx_digest}  {sfx.name}\n'
        (output / 'SHA256SUMS.txt').write_text(checksums, encoding='utf-8')
        print(json.dumps({'file': str(destination), 'sha256': digest, 'bytes': destination.stat().st_size}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).parent / 'dist')
    parser.add_argument('--product', choices=('tracker', 'quiz'), default='tracker')
    parser.add_argument('--profile', choices=('lossless', 'small', 'ultra'), default='lossless')
    parser.add_argument('--native-site-packages', type=Path)
    parser.add_argument('--seven-zip', type=Path)
    args = parser.parse_args()
    build(args.output, args.product, args.profile, args.native_site_packages, args.seven_zip)
