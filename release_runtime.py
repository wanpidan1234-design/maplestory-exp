"""Remove optional codecs that the desktop tracker does not use."""
from pathlib import Path

import pefile


def trim_tracker_runtime(app):
    app = Path(app)
    internal = app / '_internal'
    if not (app / 'MapleExpTracker.exe').is_file() or not internal.is_dir():
        raise ValueError('Expected a built MapleExpTracker runtime')
    candidates = list((internal / 'cv2').glob('opencv_videoio_ffmpeg*.dll'))
    candidates += list((internal / 'PIL').glob('_avif*.pyd'))
    # Python inference uses the self-contained pybind library. Keep the separate
    # C API DLL if a future wheel starts linking it from the Python binding.
    binding = internal / 'onnxruntime/capi/onnxruntime_pybind11_state.pyd'
    c_api = internal / 'onnxruntime/capi/onnxruntime.dll'
    if binding.is_file() and c_api.is_file():
        with pefile.PE(str(binding), fast_load=True) as binary:
            binary.parse_data_directories(directories=[1, 13])
            imports = list(getattr(binary, 'DIRECTORY_ENTRY_IMPORT', []))
            imports += list(getattr(binary, 'DIRECTORY_ENTRY_DELAY_IMPORT', []))
            if b'onnxruntime.dll' not in {entry.dll.lower() for entry in imports}:
                candidates.append(c_api)
    removed = []
    for path in candidates:
        removed.append(dict(path=path.relative_to(app).as_posix(), bytes=path.stat().st_size))
        path.unlink()
    return removed
