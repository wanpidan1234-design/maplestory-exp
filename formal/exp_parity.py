"""Compare accepted readings AND rejections from real crops and damaged fixtures."""
import argparse
from dataclasses import asdict
import hashlib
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
from game_capture import GameCapture


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--band",type=Path,action="append",default=[])
    p.add_argument("inputs",type=Path,nargs="+")
    args=p.parse_args()
    exe=args.binary.resolve()
    runtime=Path(onnxruntime.__file__).resolve().parent/"capi"/"onnxruntime.dll"
    model=next(Path(rapidocr_onnxruntime.__file__).resolve().parent.rglob("ch_PP-OCRv3_rec_infer.onnx"))
    for band in args.band:
        image=cv2.imread(str(band))
        expected=GameCapture().crop(image)[1]
        actual=json.loads(subprocess.check_output([exe,"locate",band],encoding="utf8"))
        assert [expected[k] for k in ("left","top","width","height")]==actual,(band.name,expected,actual)
    unique={}
    for item in args.inputs:
        for path in (sorted(item.glob("*.png")) if item.is_dir() else [item]):
            unique.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(),path)
    paths=list(unique.values())
    assert paths
    ref=ExperienceOCR()
    differences=[]
    accepted=0
    for i in range(0,len(paths),48):
        batch=paths[i:i+48]
        lines=subprocess.check_output([exe,"exp",runtime,model,*batch],encoding="utf8").splitlines()
        assert len(lines)==len(batch)
        for path,line in zip(batch,lines):
            expected=ref.read(cv2.imread(str(path)))[0]
            expected=asdict(expected) if expected is not None else None
            accepted+=expected is not None
            if json.loads(line)!=expected:
                differences.append(path.name)
    print("bands",len(args.band),"distinct crops",len(paths),"reference accepted",accepted,
          "reference rejected",len(paths)-accepted,"mismatches",len(differences))
    if differences:
        raise SystemExit(str(differences[:15]))


if __name__=="__main__":
    main()
