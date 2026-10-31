"""Collect the public CMSC map catalogue and its locally viewable images.

Run from any directory. Cached source responses are immutable for this snapshot;
use a new --snapshot directory for a later collection. No game data is modified.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import urlopen

from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parent
SITE = "https://mxdzlk.com"
STATIC = "https://static.mxdzlk.com"
TZ = timezone(timedelta(hours=8))
LOCK = threading.Lock()
STOP = threading.Event()


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


class Collector:
    def __init__(self, snapshot):
        self.snapshot = ROOT / "sources" / snapshot
        self.manifest_path = self.snapshot / "requests.json"
        self.requests = json.loads(self.manifest_path.read_text(encoding="utf-8")) if self.manifest_path.exists() else {}

    def get(self, url, path):
        old = self.requests.get(url)
        if path.exists() and old and old.get("sha256") == hashlib.sha256(path.read_bytes()).hexdigest():
            return path.read_bytes()
        if STOP.is_set():
            raise RuntimeError("Collection stopped after access denial/rate limiting")
        for attempt in range(3):
            try:
                with urlopen(url, timeout=35) as response:
                    blob = response.read()
                    meta = {"url": url, "retrieved_at": now(), "status": response.status,
                            "content_type": response.headers.get("Content-Type"),
                            "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob),
                            "file": path.relative_to(ROOT).as_posix()}
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_bytes(blob)
                tmp.replace(path)
                with LOCK:
                    self.requests[url] = meta
                    write_json(self.manifest_path, self.requests)
                time.sleep(.15)
                return blob
            except HTTPError as exc:
                if exc.code in (401, 403, 429):
                    STOP.set()
                    raise
                if exc.code == 404 or attempt == 2:
                    raise
            except Exception:
                if attempt == 2:
                    raise
            time.sleep(1 + attempt)

    def html(self, url, filename):
        return BeautifulSoup(self.get(url, self.snapshot / filename), "html.parser")

    @staticmethod
    def rows(soup):
        rows = []
        for tr in soup.select("table tbody tr"):
            cells = tr.find_all("td", recursive=False)
            if len(cells) != 5:
                continue
            link = cells[2].find("a", href=True)
            if not link or not re.search(r"/map/\d+/?$", link["href"]):
                continue
            map_id = int(cells[1].get_text(strip=True))
            img = cells[0].find("img")
            src = img.get("src", "") if img else ""
            if "/CMSCV002/" not in src:
                raise ValueError(f"Unexpected catalogue image version: {src}")
            rows.append({"id": map_id, "name": cells[2].get_text(" ", strip=True),
                         "street": cells[3].get_text(" ", strip=True),
                         "region": cells[4].get_text(" ", strip=True),
                         "source_url": urljoin(SITE, link["href"]),
                         "source_mini": src, "listed": True})
        return rows

    def catalogue(self):
        first = self.html(SITE + "/map/", "catalogue-001.html")
        placeholder = first.select_one('input[name="keyword"]')["placeholder"]
        expected = int(re.search(r"(\d+)条", placeholder).group(1))
        first_rows = self.rows(first)
        pages = math.ceil(expected / len(first_rows))
        all_rows = {1: first_rows}
        def page(n):
            return n, self.rows(self.html(f"{SITE}/map/?page_num={n}", f"catalogue-{n:03d}.html"))
        with ThreadPoolExecutor(max_workers=3) as pool:
            for future in as_completed([pool.submit(page, n) for n in range(2, pages + 1)]):
                n, rows = future.result()
                all_rows[n] = rows
        records = [r for n in sorted(all_rows) for r in all_rows[n]]
        if len(records) != expected or len({r["id"] for r in records}) != expected:
            raise ValueError(f"Catalogue changed or is incomplete: {len(records)} / {expected}")
        print(f"Catalogue: {expected} unique maps, {pages} pages", flush=True)
        return records, expected, pages

    def layouts(self):
        soup = self.html(SITE + "/map-viewer/orbis/", "viewer-orbis.html")
        links = {urljoin(SITE, a["href"]): a.get_text(" ", strip=True) for a in soup.select("a[href]")
                 if re.fullmatch(r"(?:https://mxdzlk.com)?/map-viewer/[a-z]+/", a["href"])}
        result = []
        for url, label in links.items():
            key = url.rstrip("/").split("/")[-1]
            page = soup if key == "orbis" else self.html(url, f"viewer-{key}.html")
            script = next(x.get_text() for x in page.select("script") if "window.WanmxdMapViewer =" in x.get_text())
            config = json.loads(re.search(r"window.WanmxdMapViewer\s*=\s*(\{.*?\});", script).group(1))
            if config["version"] != "CMSC" or config["staticVersion"] != "CMSCV002":
                raise ValueError(f"Unexpected layout version for {key}")
            data = json.loads(self.get(config["dataUrl"], self.snapshot / f"layout-{key}.json"))
            result.append({"key": key, "label": label, "source_url": config["dataUrl"], "data": data})
        print(f"Layouts: {len(result)} regions", flush=True)
        return result

    def enrich(self, record, node):
        item = dict(record)
        soup = self.html(item["source_url"], f"details/{item['id']}.html")
        image = next((x for x in soup.select("img[src]") if f"/map/{item['id']}/preview_half.webp" in x["src"]), None)
        if not image or "/CMSCV002/" not in image["src"]:
            raise ValueError(f"Missing CMSCV002 full image declaration for {item['id']}")
        item["source_image"] = image["src"]
        item["version"] = "CMSC"
        item["asset_version"] = "CMSCV002"
        item["is_city"] = node.get("is_city") if node else None
        item["monsters"] = []
        item["npcs"] = []
        item["connections"] = []
        for table in soup.select("table"):
            headers = [x.get_text(" ", strip=True) for x in table.select("thead th")]
            for tr in table.select("tbody tr"):
                td = tr.find_all("td", recursive=False)
                values = [x.get_text(" ", strip=True) for x in td]
                if len(values) != len(headers):
                    continue
                row = dict(zip(headers, values))
                if "HP" in row and "等级" in row and "名称" in row:
                    item["monsters"].append({"id": row.get("编号"), "name": row["名称"],
                                             "level": row["等级"], "exp": row.get("经验"),
                                             "hp": row["HP"], "count": row.get("数量")})
                elif "地图编号" in row and "名称" in row and row["地图编号"].isdigit():
                    item["connections"].append({"id": int(row["地图编号"]), "name": row["名称"]})
        if node:
            item["npcs"] = node.get("npcs", [])
            if not item["monsters"]:
                item["monsters"] = node.get("monsters", [])
        # Detail-page NPC links also cover event/instance maps outside region layouts.
        for a in soup.select('a[href]'):
            match = re.search(r"/npc/(\d+)/?$", a["href"])
            name = a.get_text(" ", strip=True)
            if match and name and not any(str(x["id"]) == match[1] for x in item["npcs"]):
                item["npcs"].append({"id": int(match[1]), "name": name})
        item["images"] = {}
        for kind, url in (("full", item["source_image"]), ("mini", item["source_mini"])):
            path = ROOT / "images" / str(item["id"]) / ("preview_half.webp" if kind == "full" else "preview_mini.webp")
            try:
                self.get(url, path)
                with Image.open(path) as im:
                    im.verify()
                with Image.open(path) as im:
                    width, height = im.size
                item["images"][kind] = {"path": path.relative_to(ROOT).as_posix(), "width": width, "height": height,
                                        "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                item["images"][kind] = {"path": None, "error": "Source returned HTTP 404"}
        return item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", default="20261101")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.snapshot):
        parser.error("snapshot must be a simple directory name")
    collector = Collector(args.snapshot)
    records, expected, pages = collector.catalogue()
    layouts = collector.layouts()
    nodes = {}
    for layout in layouts:
        for k, n in layout["data"]["nodes"].items():
            nodes[int(k)] = n
    extras = sorted(set(nodes) - {r["id"] for r in records})
    # Catalogue is the declared completeness denominator. Layout-only IDs are
    # retained separately, without inventing an image URL or claiming inclusion.
    write_json(collector.snapshot / "layout-only-maps.json", [{"id": k, "name": nodes[k].get("name")} for k in extras])
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(collector.enrich, r, nodes.get(r["id"])): r for r in records}
        for i, future in enumerate(as_completed(jobs), 1):
            row = jobs[future]
            try:
                item = future.result()
                results.append(item)
                write_json(collector.snapshot / f"records/{item['id']}.json", item)
            except Exception as exc:
                errors.append({"id": row["id"], "name": row["name"], "error": str(exc)})
                print(f"ERROR {row['id']}: {exc}", flush=True)
            if i % 25 == 0 or i == len(jobs):
                print(f"Maps: {i}/{len(jobs)}, complete={len(results)}, errors={len(errors)}", flush=True)
    results.sort(key=lambda r: r["id"])
    manifest = {"schema_version": 1, "title": "冒险岛地图集", "scope": "cn-classic", "version": "CMSC",
                "asset_version": "CMSCV002", "collected_at": now(), "source_url": SITE + "/map/",
                "source_name": "怀旧冒险岛资料库", "expected_maps": expected, "catalogue_pages": pages,
                "collected_maps": len(results), "layout_count": len(layouts), "layout_only_ids": extras,
                "image_count": sum(bool(im.get("path")) for r in results for im in r["images"].values()),
                "image_bytes": sum(im.get("bytes", 0) for r in results for im in r["images"].values()),
                "status": "complete" if len(results) == expected and not errors else "partial",
                "errors": errors, "evidence_status": "provisional", "current_access_verified": False,
                "limitations": ["完整性仅针对采集时该站 CMSC 地图目录，不代表游戏全部内部地图或全部区服。",
                                "地图、怪物和传送关系来自单一第三方资料站，未逐图实机核验。",
                                "preview_half 为来源提供的半尺寸全貌，不是原始游戏素材。",
                                "限本地查阅，保留来源；未获得再发布授权。"]}
    payload = {"meta": manifest, "maps": results}
    write_json(ROOT / "data" / "maps.json", payload)
    write_json(ROOT / "data" / "layouts.json", layouts)
    write_json(ROOT / "data" / "manifest.json", manifest)
    (ROOT / "data" / "maps.js").write_text("window.MAP_ATLAS = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
