"""Verify local map coverage, source provenance and every downloaded image."""
from collections import Counter
import hashlib
import json
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent


def main():
    payload = json.loads((ROOT / "data/maps.json").read_text(encoding="utf-8"))
    meta, maps = payload["meta"], payload["maps"]
    errors, missing = [], []
    ids = {m["id"] for m in maps}
    if len(maps) != len(ids) or len(ids) != meta["expected_maps"]:
        errors.append("Catalogue count/unique IDs do not match the source denominator")
    image_count, total_bytes = 0, 0
    for m in maps:
        if m["version"] != "CMSC" or m["asset_version"] != "CMSCV002":
            errors.append(f"Map {m['id']}: incorrect version")
        if m["source_url"] != f"https://mxdzlk.com/map/{m['id']}/":
            errors.append(f"Map {m['id']}: unexpected source URL")
        for kind in ("full", "mini"):
            info = m["images"][kind]
            if not info.get("path"):
                missing.append({"id": m["id"], "kind": kind, "reason": info.get("error")})
                continue
            path = (ROOT / info["path"]).resolve()
            if not path.is_relative_to(ROOT):
                errors.append(f"Map {m['id']}: path outside atlas")
                continue
            try:
                content = path.read_bytes()
                if len(content) != info["bytes"] or hashlib.sha256(content).hexdigest() != info["sha256"]:
                    errors.append(f"Image checksum mismatch: {info['path']}")
                with Image.open(path) as im:
                    if im.format != "WEBP" or list(im.size) != [info["width"], info["height"]]:
                        errors.append(f"Image format/size mismatch: {info['path']}")
                    im.load()
                image_count += 1
                total_bytes += len(content)
            except Exception as exc:
                errors.append(f"{info['path']}: {exc}")
    if image_count != meta["image_count"] or total_bytes != meta["image_bytes"]:
        errors.append("Image manifest totals do not match")
    layouts = json.loads((ROOT / "data/layouts.json").read_text(encoding="utf-8"))
    layout_ids = {int(key) for layout in layouts for key in layout["data"]["nodes"]}
    if sorted(layout_ids - ids) != meta["layout_only_ids"]:
        errors.append("Region layout coverage mismatch")
    js = (ROOT / "data/maps.js").read_text(encoding="utf-8")
    if json.loads(js.removeprefix("window.MAP_ATLAS = ").strip().removesuffix(";")) != payload:
        errors.append("Offline JavaScript data differs from JSON catalogue")
    source_count = 0
    for manifest in (ROOT / "sources").glob("*/requests.json"):
        for record in json.loads(manifest.read_text(encoding="utf-8")).values():
            path = ROOT / record["file"]
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
                errors.append(f"Source checksum mismatch: {record['file']}")
            source_count += 1
    external_connections = sorted({c["id"] for m in maps for c in m["connections"] if c["id"] not in ids})
    report = {"result": "pass" if not errors else "fail", "maps": len(maps), "source_expected_maps": meta["expected_maps"],
              "regions": dict(Counter(m["region"] for m in maps)), "layout_count": len(layouts),
              "layout_unique_maps": len(layout_ids), "images": image_count, "image_bytes": total_bytes,
              "source_responses": source_count, "missing_source_images": missing,
              "connections": sum(len(m["connections"]) for m in maps),
              "external_connection_ids": external_connections, "errors": errors}
    target = ROOT / "verification/data-check.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if not errors else 1)


if __name__ == "__main__":
    main()
