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
    finally:
        root.destroy()


if __name__=="__main__":
    main()
