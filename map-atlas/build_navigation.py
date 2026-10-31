"""Compile source coordinates and explicit portal relationships for map navigation.

Source-layout coordinates remain unchanged. Added positions are explicitly tagged
as schematic, never presented as measured world/geographic coordinates.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import urlopen

from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'sources/20261101-spatial'
SOURCE.mkdir(parents=True, exist_ok=True)
WORLD_NAMES = {'WorldMap': '世界总览', 'WorldMap000': '彩虹岛', 'WorldMap010': '金银岛', 'WorldMap011': '诺特勒斯船内',
               'WorldMap012': '林中之城', 'WorldMap020': '天空之城与冰峰雪域', 'WorldMap021': '废矿区'}
REGION_KEYS = {'彩虹村': 'mapleisland', '射手村': 'henesys', '魔法密林': 'ellinia', '勇士部落': 'perion',
               '废弃都市': 'kerningcity', '明珠港': 'lithharbor', '林中之城': 'sleepywood', '黄金海岸': 'florinabeach',
               '诺特勒斯': 'nautilus', '天空之城': 'orbis', '冰峰雪域': 'elnath', '忍苦树林': 'patience',
               '地铁三号线工地': 'subway', '沉睡森林': 'deepforest', '万圣节雪原派对': 'halloween',
               '月妙的年糕组队任务': 'moonrabbit', '废弃都市组队任务': 'kerningquest', '女神塔组队任务': 'orbisquest'}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def fetch(url, filename, form=None):
    path = ROOT / filename
    manifest_path = SOURCE / 'requests.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    key = url + ('#' + urlencode({k: v for k, v in form.items() if k != '_ajax_nonce'}) if form else '')
    if path.exists() and key in manifest and hashlib.sha256(path.read_bytes()).hexdigest() == manifest[key]['sha256']:
        return path.read_bytes()
    with urlopen(url, data=urlencode(form).encode() if form else None, timeout=30) as response:
        data = response.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    manifest[key] = {'url': url, 'method': 'POST' if form else 'GET',
                     'parameters': {k: v for k, v in form.items() if k != '_ajax_nonce'} if form else None,
                     'retrieved_at': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
                     'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data), 'file': filename}
    write(manifest_path, manifest)
    return data


def node_box(m, source=None):
    im = m['images']['mini']
    if source:
        w = max(304, min(760, source['width']))
        return {'id': m['id'], 'x': source['x'], 'y': source['y'], 'width': w,
                'height': min(240, (w - 40) * im['height'] / max(1, im['width'])) + 84,
                'position_kind': 'source-layout', 'source_x': source['x'], 'source_y': source['y']}
    return {'id': m['id'], 'x': 0, 'y': 0, 'width': 330, 'height': 245, 'position_kind': 'schematic'}


def intersects(a, b, pad=80):
    return a['x'] < b['x'] + b['width'] + pad and a['x'] + a['width'] + pad > b['x'] and a['y'] < b['y'] + b['height'] + pad and a['y'] + a['height'] + pad > b['y']


def main():
    payload = json.loads((ROOT / 'data/maps.json').read_text(encoding='utf-8'))
    maps = {m['id']: m for m in payload['maps']}
    layouts = json.loads((ROOT / 'data/layouts.json').read_text(encoding='utf-8'))
    layouts = {l['key']: l for l in layouts}
    positions, portals = {}, {}
    nonce = None
    for m in maps.values():
        html = (ROOT / f"sources/20261101/details/{m['id']}.html").read_text(encoding='utf-8')
        if nonce is None:
            nonce = re.search(r"nonce:\s*'([^']+)'", html).group(1)
        soup = BeautifulSoup(html, 'html.parser')
        tag = soup.select_one('[data-world-map-id]')
        if tag:
            positions[m['id']] = {'world': tag['data-world-map-id'], 'x': float(tag['data-spot-x']),
                                 'y': float(tag['data-spot-y']), 'type': int(tag['data-map-type']),
                                 'source': m['source_url']}
        markers = []
        for portal in soup.select('[data-map-marker="portal"]'):
            target = portal.get('data-map-tooltip-id', '')
            left = re.search(r'left:([\d.\-]+)%', portal.get('style', ''))
            top = re.search(r'top:([\d.\-]+)%', portal.get('style', ''))
            if target.isdigit() and int(target) in maps and left and top:
                markers.append({'to': int(target), 'left': float(left.group(1)) / 100, 'top': float(top.group(1)) / 100})
        portals[m['id']] = markers
    worlds = []
    for key in ['WorldMap', *sorted({p['world'] for p in positions.values()})]:
        form = {'action': 'mxd_worldmap_get_details', 'worldMapId': key, '_ajax_nonce': nonce}
        response = json.loads(fetch('https://mxdzlk.com/wp-admin/admin-ajax.php', f'sources/20261101-spatial/{key}-details.json', form))
        assert response.get('success'), response
        info = response['data']
        assert info['world_map_id'] == key
        # The image URL pattern and origin transform are declared in the saved
        # detail-page WorldMapViewer. Do not treat unlabeled background spots as
        # currently accessible maps; only CMSC detail-page coordinates are used.
        image_url = f'https://static.mxdzlk.com/images/map/WorldMap/{key}.png'
        path = f'images/worlds/{key}.png'
        fetch(image_url, path)
        with Image.open(ROOT / path) as image:
            image.load()
            size = image.size
        assert size == (int(info['width']), int(info['height']))
        points = []
        for mid, p in positions.items():
            if p['world'] == key:
                points.append({'id': mid, 'x': p['x'] + int(info['origin_x']), 'y': p['y'] + int(info['origin_y']), 'type': p['type']})
        if key == 'WorldMap':
            form['action'] = 'mxd_worldmap_get_coordinates'
            coords = json.loads(fetch('https://mxdzlk.com/wp-admin/admin-ajax.php', 'sources/20261101-spatial/WorldMap-coordinates.json', form))
            assert coords.get('success'), coords
            points = [{'id': int(p['map_no']), 'x': float(p['spot_x']) + int(info['origin_x']),
                       'y': float(p['spot_y']) + int(info['origin_y']), 'type': int(p['map_type'])}
                      for p in coords['data'] if int(p['map_no']) in maps]
        worlds.append({'key': key, 'name': WORLD_NAMES[key], 'image': path, 'width': size[0], 'height': size[1],
                       'origin_x': int(info['origin_x']), 'origin_y': int(info['origin_y']),
                       'source_image': image_url, 'points': points, 'is_overview': key == 'WorldMap'})
        print(key, WORLD_NAMES[key], len(points), Counter(maps[p['id']]['region'] for p in points), flush=True)

    # Keep direction and evidence. Layout portal pairs and detail-page target
    # lists are two views of one source, not independent confirmation.
    arcs = {}
    def add_arc(a, b, evidence, endpoints=None):
        if a == b or a not in maps or b not in maps:
            return
        arc = arcs.setdefault((a, b), {'from': a, 'to': b, 'evidence': []})
        if evidence not in arc['evidence']:
            arc['evidence'].append(evidence)
        if endpoints and 'portals' not in arc:
            arc['portals'] = endpoints
    for m in maps.values():
        for connection in m['connections']:
            add_arc(m['id'], connection['id'], 'detail-page')
    for layout in layouts.values():
        for edge in layout['data']['edges']:
            a, b = edge['from']['map_id'], edge['to']['map_id']
            add_arc(a, b, 'layout-portals', {'from': edge['from'], 'to': edge['to']})
            if edge.get('bidirectional'):
                add_arc(b, a, 'layout-portals', {'from': edge['to'], 'to': edge['from']})
    neighbors = defaultdict(set)
    for a, b in arcs:
        neighbors[a].add(b)
        neighbors[b].add(a)
    scenes = []
    membership = {}
    for region in dict.fromkeys(m['region'] for m in maps.values()):
        key = REGION_KEYS[region]
        layout = layouts.get(key)
        region_maps = [m for m in maps.values() if m['region'] == region]
        nodes = {}
        if layout:
            for mid, node in layout['data']['nodes'].items():
                nodes[int(mid)] = node_box(maps[int(mid)], node)
        pending = [m for m in region_maps if m['id'] not in nodes]
        for m in pending:
            box = node_box(m)
            anchors = [mid for mid in neighbors[m['id']] if mid in nodes]
            if anchors:
                anchor = nodes[sorted(anchors)[0]]
                found = False
                for ring in range(1, 20):
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                        box['x'] = anchor['x'] + dx * (anchor['width'] + 180) * ring
                        box['y'] = anchor['y'] + dy * 370 * ring
                        if not any(intersects(box, other) for other in nodes.values()):
                            found = True
                            break
                    if found:
                        break
                assert found, (region, m['id'])
                box['anchor_map_id'] = anchor['id']
            else:
                # Separate disconnected components without inventing connecting
                # paths. Map IDs only order these explicitly schematic items.
                box['x'] = max((n['x'] + n['width'] for n in nodes.values()), default=-480) + 480
                box['y'] = 0
                if not layout and nodes:
                    # A compact index for unconnected instance scenes.
                    box['x'] = (len(nodes) % 4) * 500
                    box['y'] = (len(nodes) // 4) * 390
                    while any(intersects(box, other) for other in nodes.values()):
                        box['y'] += 390
            nodes[m['id']] = box
        node_ids = set(nodes)
        for mid in node_ids:
            assert mid not in membership, ('Repeated scene membership', mid)
            membership[mid] = key
        source_count = sum(n['position_kind'] == 'source-layout' for n in nodes.values())
        scene_worlds = Counter(positions[mid]['world'] for mid in node_ids if mid in positions)
        root = layout['data']['root_map_id'] if layout else min(node_ids)
        scenes.append({'key': key, 'name': '彩虹岛' if region == '彩虹村' else region,
                       'catalogue_region': region, 'root': root, 'world': scene_worlds.most_common(1)[0][0] if scene_worlds else None,
                       'kind': 'source-layout' if layout else 'schematic', 'source_count': source_count,
                       'schematic_count': len(nodes) - source_count, 'nodes': list(nodes.values()),
                       'source_url': layout['source_url'] if layout else None,
                       'annotations': layout['data'].get('annotations', []) if layout else []})
    assert set(membership) == set(maps)
    cross = [a for a in arcs.values() if membership[a['from']] != membership[a['to']]]
    nav = {'meta': {'version': 2, 'scope': 'CMSC / CMSCV002', 'maps': len(maps),
                    'world_position_maps': len(positions), 'source_layout_maps': sum(s['source_count'] for s in scenes),
                    'schematic_maps': sum(s['schematic_count'] for s in scenes), 'scene_count': len(scenes),
                    'world_count': len(worlds), 'directed_connections': len(arcs), 'cross_region_connections': len(cross),
                    'coordinate_note': '区域原始坐标保持不变；关联布局只表达传送关系，不代表真实地理坐标。',
                    'route_note': '连通路线按资料中的有向传送关系计算；船只、NPC传送、活动与任务条件未完整收录。'},
           'worlds': worlds, 'scenes': scenes, 'membership': membership, 'world_positions': positions, 'portals': portals,
           'arcs': sorted(arcs.values(), key=lambda a: (a['from'], a['to']))}
    write(ROOT / 'data/navigation.json', nav)
    (ROOT / 'data/navigation.js').write_text('window.MAP_NAVIGATION = ' + json.dumps(nav, ensure_ascii=False, separators=(',', ':')) + ';\n', encoding='utf-8')
    write(SOURCE / 'coverage.json', nav['meta'])
    print(json.dumps(nav['meta'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
