"""Exercise the native observation panel in a dedicated process."""
import argparse
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import time

import onnxruntime
import rapidocr_onnxruntime

user=ctypes.windll.user32
user.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR]
user.FindWindowW.restype=wintypes.HWND
user.GetDlgItem.argtypes=[wintypes.HWND,ctypes.c_int]
user.GetDlgItem.restype=wintypes.HWND
user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
user.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]


def wait_for(fn):
    end=time.monotonic()+12
    while time.monotonic()<end:
        result=fn()
        if result:return result
        time.sleep(0.1)
    raise RuntimeError("window did not reach expected state")


def label(hwnd):
    buf=ctypes.create_unicode_buffer(256)
    user.GetWindowTextW(hwnd,buf,len(buf))
    return buf.value


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    binary=p.parse_args().binary.resolve()
    runtime=Path(onnxruntime.__file__).resolve().parent/"capi"/"onnxruntime.dll"
    model=next(Path(rapidocr_onnxruntime.__file__).resolve().parent.rglob("ch_PP-OCRv3_rec_infer.onnx"))
    proc=subprocess.Popen([binary,"desktop",runtime,model],creationflags=subprocess.CREATE_NO_WINDOW)
    hwnd=None
    def window():
        target=user.FindWindowW("MapleRustObserverPanel",None)
        owner=wintypes.DWORD()
        if target:
            user.GetWindowThreadProcessId(target,ctypes.byref(owner))
            if owner.value==proc.pid:return target
        return None
    try:
        hwnd=wait_for(window)
        button=wait_for(lambda:user.GetDlgItem(hwnd,1))
        assert label(button)=="暂停记录"
        user.SendMessageW(button,0x00F5,0,0)
        wait_for(lambda:label(button)=="继续记录")
        user.SendMessageW(button,0x00F5,0,0)
        wait_for(lambda:label(button)=="暂停记录")
    finally:
        if hwnd:user.PostMessageW(hwnd,0x0010,0,0)
        try:proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
    assert proc.returncode==0
    print("Native desktop opened; pause, resume, normal close and worker exit passed")


if __name__=="__main__":
    main()
