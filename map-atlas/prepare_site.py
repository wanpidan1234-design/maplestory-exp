"""Prepare the authorized public Sites copy without private research files."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
DEST = ROOT.parent / "sites" / "maplestory-map-atlas" / "dist"


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "atlas.css", "atlas.js", "navigation-core.js", "roar-core.js", "about.html"):
        text = (ROOT / name).read_text(encoding="utf-8")
        if name == "index.html":
            text = text.replace("冒险岛国服怀旧服本地地图集", "冒险岛国服怀旧服地图集")
            text = text.replace("离线查看地图全貌和相邻地图", "查看地图全貌和相邻地图")
            text = text.replace("地图已保存在本机", "完整地图资源已收录")
            text = text.replace("href=\"README.md\"", "href=\"about.html\"")
            text = text.replace("地图目录未能加载。请保留整个 map-atlas 文件夹，再重新打开 index.html。", "地图目录未能加载，请刷新页面后重试。")
            text = text.replace("正在加载本地地图", "正在加载地图")
        if name == "atlas.js":
            text = text.replace("本地目录共", "目录共").replace("本地图片缺失", "地图图片未能加载")
            text = text.replace("正在加载本地地图", "正在加载地图").replace("张本地图片", "张地图图片")
            text = text.replace("（站外）", "（来源站）")
        (DEST / name).write_text(text, encoding="utf-8")
    for folder in ("assets", "images"):
        shutil.copytree(ROOT / folder, DEST / folder, dirs_exist_ok=True)
    (DEST / "data").mkdir(exist_ok=True)
    payload = json.loads((ROOT / "data/maps.json").read_text(encoding="utf-8"))
    payload["meta"]["limitations"][-1] = "仅供个人查阅并保留来源；第三方素材权利归各自权利人。"
    payload["meta"]["hosting"] = "Public Codex Sites copy; local offline copy retained separately."
    for name, value in (("maps.json", payload), ("manifest.json", payload["meta"])):
        (DEST / "data" / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "data/maps.js").write_text("window.MAP_ATLAS = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    for name in ("navigation.json", "navigation.js", "city-routes.json", "city-routes.js", "roar-spots.json", "roar-spots.js"):
        shutil.copy2(ROOT / 'data' / name, DEST / 'data' / name)
    # Host only requested navigation and map resources, not scraped HTML, logs,
    # local filesystem paths, test browsers, or the parent application's files.
    forbidden = {"sources", "verification", "collect_maps.py", "verify_data.py", "browser-check.js"}
    assert not any((DEST / name).exists() for name in forbidden)
    files = [p for p in DEST.rglob("*") if p.is_file()]
    print(json.dumps({"directory": str(DEST), "files": len(files), "bytes": sum(p.stat().st_size for p in files), "maps": len(payload["maps"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
