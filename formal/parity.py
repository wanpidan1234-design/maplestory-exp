"""Differential tests against the Python baseline and bundled game data."""
import argparse
import json
import math
import random
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from auto_level import AutoLevel
from flower_cadence import FlowerCadence
from quiz_bank import load_bank, match_question
from tracker import Reading, Tracker


def run(binary, *args, payload=None):
    return subprocess.run([binary, *map(str,args)], input=payload, capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout


def ledger(binary):
    now = 0.0
    tracker = Tracker(lambda: now)
    guard = AutoLevel(tracker, lambda: now)
    rng = random.Random(71)
    events, expected = [], []
    samples = [(950,61,95),(950,61,95),(950,61,95),(50,62,4),(60,62,5),(70,62,6)]
    value=70
    for i in range(190):
        value+=rng.randrange(15)
        samples.append((value,62,None))
    for i,(value,level,pct) in enumerate(samples):
        now += 8 if i%21==10 else rng.choice([0.3,0.4,1,2,3])
        cap=1000 if i<3 else 2400
        status,gain=guard.feed(Reading(value,cap,pct),level,observed_at=now)
        events.append(dict(op="frame",at=now,value=value,level=level,cap=cap,percent=pct))
        expected.append((status,gain,tracker.total,tracker.windows.snapshot()))
    outputs=run(binary,"replay",payload="".join(json.dumps(e)+"\n" for e in events)).splitlines()
    assert len(outputs)==len(expected)
    for i,(line,(status,gain,total,windows)) in enumerate(zip(outputs,expected)):
        result=json.loads(line)
        assert (result["status"],result["gain"],result["total"])==(status,gain,total),i
        for got in result["windows"]:
            ref=windows[str(got["seconds"])]
            for left,right in [(got["per_minute"],ref["value"]),(got["observed_seconds"],ref["observed_seconds"])]:
                assert left==right or math.isclose(left,right,rel_tol=1e-9), (i,left,right)
            assert got["has_gaps"]==ref["has_gaps"]
    return len(events)


def forecast(binary):
    ref=FlowerCadence()
    events, expected=[],[]
    for offset in (0,1000):
        ref.end(offset,estimated=True)
        events.append(dict(op="end",at=offset,estimated=True)); expected.append(None)
        for t in range(1,123):
            if t==103:
                ref.end(offset+t)
                events.append(dict(op="end",at=offset+t)); expected.append(None)
            allowed=t%3!=0
            hit=ref.check_due(offset+t,allowed)
            events.append(dict(op="poll",at=offset+t,allowed=allowed,music=t%4!=0))
            expected.append(ref.last_threshold if hit else None)
        ref.cancel()
        events.append(dict(op="clear_forecast")); expected.append(None)
    results=run(binary,"replay",payload="".join(json.dumps(e)+"\n" for e in events)).splitlines()
    assert len(results)==len(events)
    for event,line,tier in zip(events,results,expected):
        got=json.loads(line)
        assert got["reminder"]==tier and got["audible"]==(tier is not None and event.get("music",False))
    return len(events)


def quiz(binary):
    entries=load_bank()
    cases=[e.question+"\n1. "+e.answer for e in entries]+["", "完全没有匹配项的长句子", "阿尔法部队的队员是谁？"]
    for text in cases:
        ref=match_question(text)
        got=json.loads(run(binary,"quiz",text))
        assert got["status"]==ref.status and (got["entry"] or {}).get("id")==getattr(ref.entry,"id",None),text
        assert math.isclose(got["score"],ref.score,abs_tol=1e-12)
        assert [row["id"] for row in got["alternatives"]]==[e.id for e in ref.alternatives]
    return len(cases)


def storage_and_routes(binary):
    from history_store import HistoryStore
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"history.sqlite3"
        db=sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE samples(timestamp REAL, day TEXT, gain INTEGER)")
            db.executemany("INSERT INTO samples VALUES(?, 'old-zone', ?)",[(57599,2),(57600,7)])
        db.close()
        before=path.read_bytes()
        days=json.loads(run(binary,"history",path))
        assert [(row["day"],row["gain"]) for row in days]==[("1970-01-01",2),("1970-01-02",7)]
        assert path.read_bytes()==before
        path=Path(tmp)/"resume.sqlite3"
        store=HistoryStore(path)
        now=10.0
        tracker=Tracker(lambda:now)
        try:
            store.begin(now=1000)
            tracker.start()
            tracker.feed(Reading(50),observed_at=now)
            now+=2
            tracker.feed(Reading(80),observed_at=now)
            saved=tracker.export_resume_state()
            store.append(["",2,80,30,30,900,54000,"ok",""],now=1002,resume_state=saved)
        finally:
            store.db.close()
        payload='{"op":"sample","at":6000,"value":250}\n{"op":"sample","at":6002,"value":260}\n'
        got=[json.loads(line) for line in run(binary,"replay","--resume",path,payload=payload).splitlines()]
        assert [(r["status"],r["gain"],r["total"]) for r in got]==[("baseline",0,30),("ok",10,40)]
        assert got[0]["windows"][0]["per_minute"]==900
        assert got[1]["windows"][0]["per_minute"]==600
    atlas=ROOT/"map-atlas"/"data"
    assert json.loads(run(binary,"route",atlas,0,10000))==[0,10000]
    assert json.loads(run(binary,"route",atlas,0,4294967295)) is None


def hud(binary):
    import numpy as np
    from PIL import Image
    from hud_digits import HudDigits

    reference=HudDigits()
    count=0
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"hud.png"
        for variants in reference.templates.values():
            for mask in variants:
                pixels=np.repeat(np.pad((mask>0).astype(np.uint8)*255,3)[:,:,None],3,axis=2)
                Image.fromarray(pixels).save(path)
                expected=reference.read(pixels)
                assert json.loads(run(binary,"hud",path))==expected
                count+=1
    return count


def combat(binary):
    from combat_tracker import CombatTracker
    from monster_counter import MonsterTracker

    tracker, monsters = CombatTracker(), MonsterTracker()
    events, expected = [], []
    for i in range(40):
        at = i*0.1 + (2 if i>=30 else 0)
        vitals={"hp":[100-i//3,100],"mp":[20+i//5,40]}
        hits=[dict(kind="damage_dealt",value=(i//5+1)*80,score=0.95,
                   box=[60+i,100,20,20],source="classic-glyphs" if i%5==1 else "ocr")]
        events.append(dict(op="combat",at=at,vitals=vitals,damage=hits))
        expected.append([(e["kind"],e["amount"]) for e in tracker.feed(at,vitals,hits)])
        bars=[dict(name=None if i<7 else "青龙",empty=i%10>=3,box=[100,50,90,10])]
        moving=i==19
        events.append(dict(op="monsters",at=at,bars=bars,moving=moving,scale=1))
        expected.append([(e["action"],e["name"],e["track_id"]) for e in monsters.feed(at,bars,moving)])
    lines=run(binary,"replay",payload="".join(json.dumps(e)+"\n" for e in events)).splitlines()
    assert len(lines)==len(events)
    for event,line,reference in zip(events,lines,expected):
        effects=json.loads(line)["events"]
        actual=[(e["kind"],e["amount"]) if event["op"]=="combat" else
                (e["kind"],e["name"],e["track"]) for e in effects]
        assert actual==reference,(event,actual,reference)
    return len(events)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    binary=p.parse_args().binary.resolve(strict=True)
    print("ledger frames",ledger(binary),flush=True)
    print("forecast events",forecast(binary),flush=True)
    print("quiz cases",quiz(binary),flush=True)
    print("HUD template variants",hud(binary),flush=True)
    print("combat and monster frames",combat(binary),flush=True)
    storage_and_routes(binary)
    print("SQLite Beijing midnight and read-only query, directed route and absent endpoint passed")


if __name__=="__main__":
    main()
