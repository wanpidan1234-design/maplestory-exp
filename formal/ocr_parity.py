"""Compare native PP-OCRv3 line outputs with the pinned Python engine."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import cv2
import onnxruntime
import rapidocr_onnxruntime

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from experience_ocr import ExperienceOCR
from level_ocr import read_level


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("images",type=Path,nargs="+")
    args=p.parse_args()
    runtime=Path(onnxruntime.__file__).resolve().parent/"capi"/"onnxruntime.dll"
    model=next(Path(rapidocr_onnxruntime.__file__).resolve().parent.rglob("ch_PP-OCRv3_rec_infer.onnx"))
    out=subprocess.run([str(args.binary.resolve()),"ocr",str(runtime),str(model),*(str(path.resolve()) for path in args.images)],
                       check=True,capture_output=True,text=True,encoding="utf8")
    rows=[json.loads(line) for line in out.stdout.splitlines()]
    assert len(rows)==len(args.images)
    reference=ExperienceOCR()
    maximum=0
    for path,row in zip(args.images,rows):
        image=cv2.imread(str(path),cv2.IMREAD_COLOR)
        assert image is not None,path
        raw,score=reference.recognize_exp(image)
        assert raw==row["text"],path.name
        maximum=max(maximum,abs(score-row["score"]))
    print("raw CTC strings matched",len(rows),"maximum absolute score difference",maximum)
    assert maximum<0.0001
    levels=[path for path in args.images if path.name.startswith("level-")]
    if levels:
        out=subprocess.run([str(args.binary.resolve()),"level",str(runtime),str(model),*(str(p.resolve()) for p in levels)],
                           check=True,capture_output=True,text=True,encoding="utf8")
        got=[json.loads(line) for line in out.stdout.splitlines()]
        expected=[read_level(cv2.imread(str(p)),reference)[0] for p in levels]
        assert got==expected,(got,expected)
        print("level badge decisions matched",len(got),got)


if __name__=="__main__":
    main()
