"""Add city-origin metadata without treating return maps as forward entrances."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parent
CITY_IDS=[1010000,60000,100000000,101000000,102000000,103000000,104000000,105040300,110000000,120000000,200000000,211000000]
SCENE_CITY={'mapleisland':1010000,'henesys':100000000,'ellinia':101000000,'perion':102000000,'kerningcity':103000000,
            'lithharbor':104000000,'sleepywood':105040300,'florinabeach':110000000,'nautilus':120000000,
            'orbis':200000000,'elnath':211000000,'patience':101000000,'subway':103000000,'deepforest':105040300,
            'moonrabbit':100000000,'kerningquest':103000000,'orbisquest':200000000,'halloween':211000000}


def main():
    maps=json.loads((ROOT/'data/maps.json').read_text(encoding='utf-8'))['maps']
    by_id={m['id']:m for m in maps}
    nav=json.loads((ROOT/'data/navigation.json').read_text(encoding='utf-8'))
    returns={}
    for m in maps:
        path=ROOT/'sources/20261101/details'/f"{m['id']}.html"
        soup=BeautifulSoup(path.read_bytes(),'html.parser')
        dt=next((tag for tag in soup.select('dt') if '回城' in tag.get_text()),None)
        dd=dt.find_next_sibling('dd') if dt else None
        a=dd.find('a',href=True) if dd else None
        match=re.search(r'/map/(\d+)',a['href']) if a else None
        returns[m['id']]=int(match.group(1)) if match else None
    cities=[{'id':mid,'name':by_id[mid]['name'],'source_url':by_id[mid]['source_url']} for mid in CITY_IDS]
    assert all(by_id[mid]['is_city'] for mid in CITY_IDS)
    defaults={}
    for m in maps:
        mid=m['id'];scene=nav['membership'][str(mid)];current=mid;chain=[];city=None
        while current in returns and current not in chain:
            chain.append(current)
            if current in CITY_IDS:city=current;break
            current=returns[current]
        basis='return-map-chain' if city is not None else 'region-reference'
        if city is None:city=SCENE_CITY[scene]
        hint=None
        if scene in ('moonrabbit','kerningquest','orbisquest'):
            hint='组队副本的入场及阶段传送未完整收录，不能把返回地图当成可反向进入的入口。'
        elif scene in ('patience','subway','deepforest'):
            hint='跳跃任务的入场关系未收录，请在游戏内确认对应任务或 NPC 入口。'
        elif scene=='halloween':
            hint='此处的出发主城仅作地区参考；活动地图需要按当期活动任务进入，当前数据没有普通传送路线。'
        elif mid in (0,10000,20000,20001,30000):
            hint='新手教学场景含单向传送，资料没有从主城返回这里的连续路径。'
        defaults[str(mid)]={'city_id':city,'basis':basis,'return_map_id':returns[mid],
                            'return_chain':chain,'source_url':m['source_url'],'entry_hint':hint}
    result={'meta':{'schema_version':1,'maps':len(maps),'cities':len(cities),'source_snapshot':'20261101',
                    'navigation_sha256':hashlib.sha256((ROOT/'data/navigation.json').read_bytes()).hexdigest(),
                    'default_basis_counts':dict(Counter(r['basis'] for r in defaults.values())),
                    'note':'默认起点优先取回城点链中的主城，其次为地区参考主城；回城点只用于选起点，不生成道路。'},
            'cities':cities,'defaults':defaults}
    (ROOT/'data/city-routes.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'data/city-routes.js').write_text('window.MAP_CITY_ROUTES = '+json.dumps(result,ensure_ascii=False,separators=(',',':'))+';\n',encoding='utf-8')
    print(json.dumps(result['meta'],ensure_ascii=False))


if __name__=='__main__':main()
