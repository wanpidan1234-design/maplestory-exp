"""Create a portable, icon-branded 7-Zip self-extracting download."""
from pathlib import Path
import shutil
import subprocess
import tempfile


def make_sfx(app, destination, seven_zip, icon_path, *, version_info=None):
    from PyInstaller import config
    from PyInstaller.utils.win32 import icon, versioninfo

    app, destination, seven_zip = map(Path, (app, destination, seven_zip))
    stub_source = seven_zip.parent / '7z.sfx'
    if not seven_zip.is_file() or not stub_source.is_file():
        raise ValueError('A 7-Zip executable and its matching 7z.sfx are required')
    if not (app / 'MapleExpTracker.exe').is_file():
        raise ValueError('Expected a complete MapleExpTracker application folder')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='maple-sfx-', dir=destination.parent) as directory:
        folder = Path(directory)
        stub = folder / 'maple.sfx'
        shutil.copy2(stub_source, stub)
        old_workpath = config.CONF.get('workpath')
        config.CONF['workpath'] = str(folder)
        try:
            icon.CopyIcons(str(stub), str(icon_path))
        finally:
            if old_workpath is None:
                config.CONF.pop('workpath', None)
            else:
                config.CONF['workpath'] = old_workpath
        if version_info is not None:
            versioninfo.write_version_info_to_executable(str(stub), version_info)
        archive = folder / destination.name
        command = [str(seven_zip.resolve()), 'a', str(archive.resolve()), app.name,
                   '-mx=9', '-md=128m', '-mfb=273', '-ms=on', '-mmt=2',
                   '-myx=9', '-mqs=on', '-bb0', '-bsp0', '-sfx' + str(stub.resolve())]
        subprocess.run(command, cwd=app.parent, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        subprocess.run([str(seven_zip.resolve()), 't', str(archive.resolve()), '-bb0', '-bsp0'],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        archive.replace(destination)
    return destination
