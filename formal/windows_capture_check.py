"""Check the native capture entry with a disposable visible fixture on Windows."""
import argparse
import ctypes
import json
import subprocess
import tkinter as tk
from pathlib import Path
from PIL import Image, ImageTk

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--exp-crop",type=Path)
    args=parser.parse_args()
    win=ctypes.windll.user32
    title="冒险岛怀旧服"
    if win.FindWindowW(None,title):
        raise SystemExit("Fixture skipped: a game window is already open")
    win.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    root=tk.Tk()
    try:
        root.title(title)
        root.geometry("760x160+100+100")
        root.configure(bg="black")
        canvas=tk.Canvas(root,width=760,height=160,bg="black",highlightthickness=0)
        canvas.pack()
        bank=json.loads((ROOT/"assets/hud-digits.json").read_text(encoding="utf8"))
        data=bank["templates"]["7"][0]
        h,w=len(data),len(data[0])
        pixels=Image.new("RGB",(w+12,h+12))
        for y,row in enumerate(data):
            for x,on in enumerate(row):
                if on: pixels.putpixel((6+x,6+y),(255,255,255))
        image=ImageTk.PhotoImage(pixels)
        canvas.create_image(20,20,image=image,anchor="nw")
        root.lift()
        root.update()
        result=subprocess.run([args.binary.resolve(),"hud","20","20",str(w+12),str(h+12)],
                              capture_output=True,text=True,encoding="utf8",check=True)
        assert json.loads(result.stdout)=={"value":7},result.stdout
        print("Win32 visible test window -> client pixels -> Rust HUD digit 7")
        canvas.create_text(16,80,text="在魔法密林见不到的 NPC 是谁？",anchor="nw",
                           fill="white",font=("Microsoft YaHei",20))
        root.update()
        result=subprocess.run([args.binary.resolve(),"quiz","8","70","730","78"],
                              capture_output=True,text=True,encoding="utf8",check=True)
        observed=json.loads(result.stdout)
        assert "魔法密林" in observed["text"].replace(" ",""),observed["text"]
        assert observed["result"]["status"]=="uncertain"
        assert observed["result"]["entry"]["answer"]=="露尔"
        print("Win32 visible test window -> Chinese Windows OCR -> ranked quiz answer")
        if args.exp_crop:
            import cv2
            import onnxruntime
            import rapidocr_onnxruntime
            import sys
            sys.path.insert(0,str(ROOT))
            from experience_ocr import ExperienceOCR
            root.geometry("760x420+100+100")
            canvas.configure(height=420)
            fixture=Image.new("RGB",(760,420))
            with Image.open(ROOT/"assets/exp-anchor.png") as anchor:
                fixture.paste(anchor.convert("RGB"),(40,375))
            with Image.open(args.exp_crop) as field:
                fixture.paste(field.convert("RGB"),(92,375))
            shown=ImageTk.PhotoImage(fixture)
            canvas.create_image(0,0,image=shown,anchor="nw")
            root.update()
            runtime=Path(onnxruntime.__file__).resolve().parent/"capi"/"onnxruntime.dll"
            model=next(Path(rapidocr_onnxruntime.__file__).resolve().parent.rglob("ch_PP-OCRv3_rec_infer.onnx"))
            out=subprocess.check_output([args.binary.resolve(),"watch",runtime,model,"1"],encoding="utf8")
            row=json.loads(out)
            ref=ExperienceOCR().read(cv2.imread(str(args.exp_crop)))[0]
            assert row["status"]=="baseline" and row["gain"]==0,row
            assert row["reading"]["current"]==ref.current and row["reading"]["percent"]==ref.percent
            print("Win32 -> automatic anchor -> PP-OCRv3 -> EXP/percent -> zero-gain baseline")
            import tempfile
            from history_store import HistoryStore
            from tracker import Tracker
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"history.sqlite3"
                for count in (2,1):
                    output=subprocess.check_output([args.binary.resolve(),"record",runtime,model,path,str(count)],encoding="utf8")
                    records=[json.loads(line) for line in output.splitlines()]
                    assert len(records)==count and records[0]["status"]=="baseline" and records[0]["gain"]==0
                store=HistoryStore(path)
                try:
                    snapshot=store.load_resume_state()
                    assert snapshot and Tracker().restore_resume_state(snapshot)
                    assert store.seq==3 and store.last_elapsed>0 and snapshot["total"]==0
                finally:
                    store.db.close()
                print("Rust recording restart -> Python v1 reader restored one session and three rows")
    finally:
        root.destroy()


if __name__=="__main__":
    main()
