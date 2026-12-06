(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const payload = window.MAP_ATLAS, nav = window.MAP_NAVIGATION, Core = window.AtlasNavigation;
  if (!payload?.maps?.length || !nav?.scenes?.length || !Core) { $('load-error').hidden = false; $('canvas-title').textContent = '导航数据未能加载'; return; }
  const maps = payload.maps, index = Core.createIndex(maps, nav), byId = index.byId, scenes = index.scenes;
  const cityData = window.MAP_CITY_ROUTES;
  const roarData = window.MAP_ROAR_SPOTS, Roar = window.AtlasRoar;
  const roarSpots = new Map((roarData?.spots || []).map(s => [String(s.map_id), s]));
  let showRoarRange = true;
  let cityOverride = null, currentCityRoute = null;
  const worlds = new Map(nav.worlds.map(w => [w.key, w]));
  const nodeById = new Map(nav.scenes.flatMap(s => s.nodes.map(n => [String(n.id), n])));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[c]);
  const norm = value => String(value).normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim();
  const searchable = new Map(maps.map(m => [String(m.id), norm([m.id,m.name,m.region,m.street,...m.monsters.map(v => v.name),...m.npcs.map(v => v.name),roarSpots.has(String(m.id))?'龙咆哮 吼点 站位 '+roarSpots.get(String(m.id)).name:''].join(' '))]));
  const storageKey = 'maplestory-map-atlas-favorites-v1';
  let favorites = new Set();
  try { const saved = JSON.parse(localStorage.getItem(storageKey) || '[]'); if (Array.isArray(saved)) favorites = new Set(saved.map(String).filter(id => byId.has(id))); } catch (_) { /* Browsing does not depend on persistent storage. */ }
  const state = { selected:'200010131', scene:'orbis', world:'WorldMap', view:'world', related:true, lines:true, sidebar:'regions', favorites:false, from:null, to:null, route:[] };
  const camera = { x:0, y:0, scale:1 }, viewport = $('map-viewport'), worldLayer = $('map-world');
  let sceneBounds = {x:0,y:0,width:640,height:470}, displayedNodes = [], pointGroups = [], activeImage = null, toastTimer, paintFrame = 0;
  const routeSet = () => new Set(state.route), routePairs = () => new Set(state.route.slice(1).map((id,i) => state.route[i] + ':' + id));
  function toast(text) { $('toast').textContent = text; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 2800); }
  function worldFor(id) { return nav.world_positions[id]?.world || scenes.get(nav.membership[id])?.world || null; }
  function label(id) { const m = byId.get(String(id)); return m ? m.name + ' · ' + m.id : ''; }
  function saveHash(push = false) {
    const p = new URLSearchParams({ view:state.view, map:state.selected });
    if (state.view === 'world') p.set('world',state.world); else p.set('scene',state.scene);
    if (state.from) p.set('from',state.from); if (state.to) p.set('to',state.to);
    const hash = '#' + p;
    if (hash === location.hash) return;
    try { history[push ? 'pushState' : 'replaceState'](null,'',hash); } catch (_) { /* Local-file browsers may restrict history. */ }
  }
  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const previousMap = state.selected;
    state.selected = byId.has(p.get('map')) ? p.get('map') : '200010131';
    if (state.selected !== previousMap) cityOverride = null;
    state.scene = nav.membership[state.selected];
    state.view = ['world','region','full'].includes(p.get('view')) ? p.get('view') : (p.has('map') ? 'region' : 'world');
    state.world = worlds.has(p.get('world')) ? p.get('world') : (p.has('map') ? worldFor(state.selected) || 'WorldMap' : 'WorldMap');
    state.from = byId.has(p.get('from')) ? p.get('from') : null;
    state.to = byId.has(p.get('to')) ? p.get('to') : null;
    state.route = state.from && state.to ? Core.shortestPath(index,state.from,state.to) || [] : [];
    $('route-from').value = label(state.from); $('route-to').value = label(state.to);
    if (nodeById.get(state.selected)?.position_kind === 'schematic') state.related = true;
  }

  const regionGroups = [
    ['彩虹岛',['mapleisland']],
    ['金银岛',['henesys','ellinia','perion','kerningcity','lithharbor','sleepywood','florinabeach','nautilus']],
    ['神秘岛',['orbis','elnath']],
    ['任务与副本',['patience','subway','deepforest','moonrabbit','kerningquest','orbisquest','halloween']]
  ];
  function renderSidebar() {
    $('region-list').innerHTML = regionGroups.map(([title,keys]) => `<div class="region-heading">${escape(title)}</div>` + keys.map(key => {
      const s = scenes.get(key); return `<button data-scene="${key}" aria-current="${state.scene === key}"><span>${escape(s.name)}</span><span>${s.nodes.length}</span></button>`;
    }).join('')).join('');
    $('scene-select').innerHTML = regionGroups.map(([title,keys]) => `<optgroup label="${escape(title)}">${keys.map(key => `<option value="${key}">${escape(scenes.get(key).name)} · ${scenes.get(key).nodes.length} 张</option>`).join('')}</optgroup>`).join('');
    $('scene-select').value = state.scene;
    const list = state.favorites ? maps.filter(m => favorites.has(String(m.id))) : maps.filter(m => nav.membership[m.id] === state.scene);
    $('map-list-title').textContent = state.favorites ? `收藏的地图 · ${list.length}` : `${scenes.get(state.scene).name} · ${list.length} 张`;
    $('map-list').innerHTML = list.length ? list.map(m => `<button data-map="${m.id}" aria-current="${String(m.id) === state.selected}">${escape(m.name)}<small>${m.id}${nodeById.get(String(m.id)).position_kind === 'schematic' ? ' · 关联布局' : ''}</small></button>`).join('') : '<p class="empty-copy">暂无收藏。选择地图后点击“收藏”。</p>';
    $('regions-tab').setAttribute('aria-pressed',String(state.sidebar === 'regions'));
    $('maps-tab').setAttribute('aria-pressed',String(state.sidebar === 'maps'));
    $('region-list').hidden = state.sidebar !== 'regions'; $('sidebar-maps').hidden = state.sidebar !== 'maps';
    $('favorites-toggle').setAttribute('aria-pressed',String(state.favorites)); $('favorite-count').textContent = favorites.size;
  }
  function renderInspector() {
    const m = byId.get(state.selected), n = nodeById.get(state.selected);
    $('map-name').textContent = m.name; $('map-location').textContent = [...new Set([m.region,m.street])].join(' / '); $('map-id').textContent = 'ID ' + m.id;
    document.title = m.name + ' · 冒险岛地图导航';
    $('detail-image').src = m.images.mini.path || m.images.full.path; $('detail-image').alt = m.name + '缩略图'; $('detail-image').hidden = false;
    $('open-image').href = m.images.full.path; $('source-link').href = m.source_url;
    $('bookmark').setAttribute('aria-pressed',String(favorites.has(state.selected)));
    $('bookmark').querySelector('span').textContent = favorites.has(state.selected) ? '已收藏' : '收藏';
    $('bookmark').setAttribute('aria-label',(favorites.has(state.selected) ? '取消收藏' : '收藏') + m.name);
    const hasWorld = !!nav.world_positions[state.selected];
    $('on-world').disabled = !hasWorld;
    $('on-world').title = hasWorld ? '在世界底图中定位' : '来源未提供该地图的世界坐标，可查看区域关联位置';
    $('position-note').dataset.schematic = String(n.position_kind === 'schematic');
    $('position-note').textContent = n.position_kind === 'schematic' ? '关联布局：位置按资料关系排列，不代表真实地理坐标。' : '区域位置沿用来源布局' + (hasWorld ? '，世界位置可在底图定位。' : '；来源未提供单独世界坐标。');
    const outgoing = index.outgoing.get(state.selected);
    $('connection-count').textContent = outgoing.length;
    $('connections').innerHTML = outgoing.length ? outgoing.map(id => {
      const target = byId.get(id), cross = nav.membership[id] !== state.scene;
      return `<button data-map="${id}"><span>${escape(target.name)}${cross ? `<small>前往${escape(scenes.get(nav.membership[id]).name)}</small>` : ''}</span><span aria-hidden="true">→</span></button>`;
    }).join('') : '<p class="empty-data">资料未列出直接传送目标</p>';
    $('monster-count').textContent = m.monsters.length ? m.monsters.length + ' 种' : '';
    $('monsters').innerHTML = m.monsters.length ? m.monsters.map(monster => `<div class="monster-row"><div>${escape(monster.name)}${monster.count != null ? `<small>数量 ${escape(monster.count)}${monster.exp != null ? ' · 经验 ' + escape(monster.exp) : ''}</small>` : ''}</div>${monster.level != null ? `<strong>Lv. ${escape(monster.level)}</strong>` : ''}</div>`).join('') : '<p class="empty-data">资料未列出怪物</p>';
    $('npc-count').textContent = m.npcs.length || ''; $('npcs').textContent = m.npcs.length ? m.npcs.map(npc => npc.name).join('、') : '资料未列出 NPC';
    renderCityRoute();
    renderRoarDetails();
  }
  function roarGeometry() {
    return Roar?.geometry(roarSpots.get(state.selected), byId.get(state.selected)?.images.full, roarData?.skill.range);
  }
  function renderRoarDetails() {
    const spot = roarSpots.get(state.selected), available = !!roarGeometry();
    $('roar-select').value = spot ? state.selected : '';
    $('roar-focus').disabled = !available;
    $('roar-range').disabled = !available;
    $('roar-range').checked = showRoarRange;
    $('roar-section').hidden = !spot;
    if (!spot) return;
    $('roar-status').textContent = `${spot.status} · ${spot.video_date}`;
    $('roar-landmark').textContent = spot.landmark;
    $('roar-video').href = spot.video_url;
    $('roar-skill').href = roarData.skill.source_url;
  }
  function appendRoarOverlay() {
    const g = roarGeometry(); if (!g) return;
    const layer = svgEl('svg', {class:'roar-overlay','aria-hidden':'true'});
    const rect = svgEl('rect', {...g.rect,class:'roar-area','vector-effect':'non-scaling-stroke'});
    rect.style.display = showRoarRange ? '' : 'none'; layer.append(rect); worldLayer.append(layer);
    const marker = document.createElement('span'); marker.className = 'roar-marker';
    marker.style.left = g.anchor.x + 'px'; marker.style.top = g.anchor.y + 'px';
    marker.setAttribute('role','img'); marker.setAttribute('aria-label','龙咆哮近似站位');
    marker.innerHTML = '<span class="roar-marker-dot"></span><span class="roar-marker-label">近似站位</span>';
    worldLayer.append(marker);
  }
  function focusRoar() {
    const g = roarGeometry(); if (!g) return;
    state.view = 'full'; renderCanvas(); fitBounds(g.focus,2);
    setInspector('detail');
    if (innerWidth <= 700) viewport.scrollIntoView({block:'center',behavior:'instant'});
  }
  function renderCityRoute() {
    const section = $('city-route-section'), select = $('city-origin');
    if (!cityData?.defaults?.[state.selected]) {
      currentCityRoute = null; section.dataset.status = 'unknown';
      $('city-route-summary').textContent = '主城路线数据未加载，请刷新页面后重试。';
      $('city-route-steps').replaceChildren(); $('city-origin-note').textContent = '';
      $('city-route-gap').hidden = true; select.disabled = true; $('show-city-route').disabled = true; return;
    }
    const record = cityData.defaults[state.selected], defaultCity = byId.get(String(record.city_id));
    select.disabled = false;
    select.innerHTML = `<option value="auto">自动：${escape(defaultCity.name)}</option>` + cityData.cities.map(city => `<option value="${city.id}">${escape(city.name)}</option>`).join('');
    select.value = cityOverride || 'auto';
    const route = Core.mainCityRoute(index,cityData,state.selected,cityOverride);
    currentCityRoute = route; section.dataset.status = route.status;
    const origin = byId.get(route.origin), target = byId.get(state.selected);
    const steps = route.path || route.approach;
    $('city-route-steps').innerHTML = steps.map((id,i) => `<li><button data-map="${id}" title="地图编号 ${id}" aria-current="${id===state.selected?'location':'false'}"><span>${escape(byId.get(id).name)}</span>${i===0?'<small>出发</small>':id===state.selected?'<small>目的地</small>':''}</button></li>`).join('');
    $('city-origin-note').textContent = cityOverride ? '已使用自选主城；切换地图会恢复自动主城。' : record.basis === 'return-map-chain' ? '默认使用该图回城点对应的主城，可在上方切换。' : '默认按地区选择参考主城，可在上方切换。';
    let summary, gap = '';
    if (route.status === 'at-city') summary = '此地图就是出发主城，无需额外传送。';
    else if (route.status === 'connected') summary = `${origin.name}出发 · ${route.path.length-1} 次传送`;
    else if (route.status === 'partial') {
      summary = `${origin.name}出发 · 路线未完整`;
      gap = `已知路线可到「${byId.get(route.reference).name}」。从该参考点进入「${target.name}」的正向入口尚未收录，以下按钮只显示可达部分。`;
      if (record.entry_hint) gap += ' ' + record.entry_hint;
    } else {
      summary = `${origin?.name || '主城'}出发 · 入口待确认`;
      gap = record.entry_hint || '资料中没有从所选主城前往此图的连续路线，需进一步核对 NPC、任务或入口条件。';
    }
    $('city-route-summary').textContent = summary;
    $('city-route-gap').textContent = gap; $('city-route-gap').hidden = !gap;
    $('show-city-route').disabled = !route.path && route.status !== 'partial';
    $('show-city-route').textContent = route.status === 'partial' ? '查看已知可达部分' : '在地图上显示路线';
  }
  function setInspector(tab, scroll = false) {
    $('detail-panel').hidden = tab !== 'detail'; $('route-panel').hidden = tab !== 'route';
    $('detail-tab').setAttribute('aria-pressed',String(tab === 'detail')); $('route-tab').setAttribute('aria-pressed',String(tab === 'route'));
    if (scroll && innerWidth <= 700) $('inspector').scrollIntoView({block:'start',behavior:'instant'});
  }

  function svgEl(name, attrs) { const e = document.createElementNS('http://www.w3.org/2000/svg',name); for (const [k,v] of Object.entries(attrs)) e.setAttribute(k,String(v)); return e; }
  function previewGeometry(n) {
    const m = byId.get(String(n.id)), aspect = m.images.mini.width / m.images.mini.height;
    const h = Math.min(n.height - 84,(n.width - 40) / aspect), w = h * aspect;
    return {x:n.x + (n.width - w) / 2,y:n.y + 52 + (n.height - 84 - h) / 2,width:w,height:h};
  }
  function edgePoint(n, other, portal) {
    if (portal && Number.isFinite(portal.left) && Number.isFinite(portal.top)) { const b = previewGeometry(n); return {x:b.x + b.width * portal.left,y:b.y + b.height * portal.top}; }
    const dx = other.x - n.x, dy = other.y - n.y;
    if (Math.abs(dx) > Math.abs(dy)) return {x:n.x + (dx > 0 ? n.width : 0),y:n.y + n.height / 2};
    return {x:n.x + n.width / 2,y:n.y + (dy > 0 ? n.height : 0)};
  }
  function renderEdges(nodes) {
    const svg = svgEl('svg',{'aria-hidden':'true'}), defs = svgEl('defs',{});
    const marker = svgEl('marker',{id:'edge-arrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:9,markerHeight:9,orient:'auto',markerUnits:'userSpaceOnUse'});
    marker.append(svgEl('path',{d:'M 0 1 L 9 5 L 0 9 z',fill:'#a5bdcf',stroke:'none'})); defs.append(marker); svg.append(defs);
    const arcsByPair = new Map(nav.arcs.map(a => [a.from + ':' + a.to,a])), seen = new Set(), pathPairs = routePairs();
    for (const arc of nav.arcs) {
      const a = String(arc.from), b = String(arc.to); if (!nodes.has(a) || !nodes.has(b)) continue;
      const key = [a,b].sort().join(':'); if (seen.has(key)) continue; seen.add(key);
      const na = nodes.get(a), nb = nodes.get(b), p = edgePoint(na,nb,arc.portals?.from), q = edgePoint(nb,na,arc.portals?.to);
      const dx = q.x - p.x, dy = q.y - p.y;
      const d = Math.abs(dx) > Math.abs(dy) ? `M ${p.x} ${p.y} C ${p.x+dx*.5} ${p.y},${q.x-dx*.5} ${q.y},${q.x} ${q.y}` : `M ${p.x} ${p.y} C ${p.x} ${p.y+dy*.5},${q.x} ${q.y-dy*.5},${q.x} ${q.y}`;
      const route = pathPairs.has(a+':'+b) || pathPairs.has(b+':'+a), related = na.position_kind === 'schematic' || nb.position_kind === 'schematic';
      const path = svgEl('path',{d,'data-from':a,'data-to':b,class:'graph-edge'+(related?' is-related':'')+((a===state.selected||b===state.selected)?' is-neighbor':'')+(route?' is-route':'')+(!state.lines&&!route?' hidden-line':'')});
      if (!arcsByPair.has(b+':'+a)) path.setAttribute('marker-end','url(#edge-arrow)');
      svg.append(path);
    }
    return svg;
  }
  function renderRegion() {
    const scene = scenes.get(state.scene); const chosen = nodeById.get(state.selected);
    if (scene.kind === 'schematic' || chosen?.position_kind === 'schematic') state.related = true;
    displayedNodes = scene.nodes.filter(n => state.related || n.position_kind === 'source-layout');
    const nodeMap = new Map(displayedNodes.map(n => [String(n.id),n])), routed = routeSet();
    worldLayer.append(renderEdges(nodeMap));
    for (const n of displayedNodes) {
      const m = byId.get(String(n.id)), el = document.createElement('button');
      el.className = 'map-node'+(n.position_kind === 'schematic'?' is-schematic':'')+(m.is_city?' is-city':'')+(routed.has(String(n.id))?' is-route':'');
      el.dataset.map = String(n.id); el.dataset.positionKind = n.position_kind; el.dataset.x = n.x; el.dataset.y = n.y;
      el.style.cssText = `left:${n.x}px;top:${n.y}px;width:${n.width}px;height:${n.height}px`;
      el.setAttribute('aria-pressed',String(String(n.id)===state.selected)); el.setAttribute('aria-label',`${m.name}，${m.id}${n.position_kind==='schematic'?'，关联示意位置':''}`);
      const im = m.images.mini.path || m.images.full.path;
      el.innerHTML = `<span class="node-label">${escape(m.name)}</span><span class="node-header"><strong>${escape(m.name)}</strong><small>${m.id}</small></span><span class="node-image"><img src="${escape(im)}" alt="${escape(m.name)}" draggable="false"></span><span class="node-footer"><span>${m.is_city?'城镇':m.monsters.length?'怪物 '+m.monsters.length+' 种':'场景'}</span>${n.position_kind==='schematic'?'<em>关联布局</em>':'<span>点击查看</span>'}</span>`;
      worldLayer.append(el);
    }
    const boundsItems = [...displayedNodes];
    for (const note of scene.annotations || []) {
      const match = String(note.url || '').match(/\/map-viewer\/([a-z]+)\//), p = new URLSearchParams(String(note.url || '').split('?')[1] || '');
      if (!match || !scenes.has(match[1])) continue;
      const e = document.createElement('button'); e.className = 'scene-annotation'; e.dataset.scene = match[1];
      if (byId.has(p.get('map_id'))) e.dataset.targetMap = p.get('map_id');
      e.style.cssText = `left:${note.x}px;top:${note.y}px`; e.textContent = note.text + ' →'; worldLayer.append(e);
      boundsItems.push({x:note.x,y:note.y,width:340,height:90});
    }
    sceneBounds = Core.bounds(boundsItems,120);
    $('canvas-title').textContent = scene.name;
    $('canvas-subtitle').textContent = scene.kind === 'schematic' ? `${scene.nodes.length} 张场景 · 关联示意布局，非真实地理位置` : `${scene.source_count} 个原始位置${scene.schematic_count?' · '+scene.schematic_count+' 个关联位置':''}`;
    const external = [...new Set(nav.arcs.filter(a => nav.membership[a.from]===state.scene && nav.membership[a.to]!==state.scene).map(a=>String(a.to)))];
    $('region-exits').hidden = !external.length;
    $('region-exits').innerHTML = external.length ? '<span>区域出口</span>' + external.map(id=>`<button data-map="${id}">${escape(scenes.get(nav.membership[id]).name)} · ${escape(byId.get(id).name)} →</button>`).join('') : '';
  }
  function overviewTarget(group) {
    const counts = new Map(); for (const id of group.ids) { const key = worldFor(id); if (key) counts.set(key,(counts.get(key)||0)+1); }
    return [...counts].sort((a,b)=>b[1]-a[1])[0]?.[0] || 'WorldMap010';
  }
  function overviewScene(group) {
    const counts = new Map(); for (const id of group.ids) { const key = nav.membership[id]; counts.set(key,(counts.get(key)||0)+1); }
    return [...counts].sort((a,b)=>b[1]-a[1])[0][0];
  }
  function appendImage(src,width,height,kind,alt) {
    const image = document.createElement('img'); image.src = src; image.width = width; image.height = height; image.alt = alt; image.draggable = false; image.className = kind; image.id = 'canvas-image';
    image.addEventListener('load',paint); image.addEventListener('error',()=>{if(activeImage===image){$('canvas-message').textContent='图片未能加载，请刷新页面或检查图片文件。';$('canvas-message').hidden=false;}});
    activeImage = image; worldLayer.append(image);
  }
  function renderWorld() {
    const board = worlds.get(state.world) || worlds.get('WorldMap'); state.world = board.key;
    appendImage(board.image,board.width,board.height,'world-background',board.name+'世界地图');
    displayedNodes = []; pointGroups = Core.groupPoints(board.points); const routed = routeSet();
    pointGroups.forEach((group,i) => {
      const button = document.createElement('button'), first = byId.get(group.ids[0]), selected = group.ids.includes(state.selected);
      button.className = 'world-marker'+(group.type===0?' is-city':'')+(board.is_overview?' overview-marker':'')+(group.ids.some(id=>routed.has(id))?' is-route':'');
      button.style.cssText = `left:${group.x}px;top:${group.y}px`; button.setAttribute('aria-pressed',String(selected));
      button.dataset.group = String(i);
      const target = board.is_overview ? overviewTarget(group) : null;
      if (target) button.dataset.navWorld = target;
      const name = target ? scenes.get(overviewScene(group)).name : (group.ids.length>1 ? first.name+'等 '+group.ids.length+' 张地图' : first.name);
      button.setAttribute('aria-label',target?'进入'+name+'区域图':'在区域地图中定位'+name);
      button.innerHTML = `<span class="marker-label">${escape(target?name:first.name)}</span>${board.is_overview?'':group.ids.length>1?group.ids.length:''}`;
      worldLayer.append(button);
    });
    sceneBounds = {x:-20,y:-20,width:board.width+40,height:board.height+40};
    $('canvas-title').textContent = board.name;
    $('canvas-subtitle').textContent = board.is_overview ? '按来源世界底图位置进入地区，再查看地图连接' : `${board.points.length} 张地图有位置标注 · 点击标点进入区域连线`;
    $('world-select').value = state.world;
    $('region-exits').hidden = true;
  }
  function renderFull() {
    const m = byId.get(state.selected), info = m.images.full; displayedNodes = [];
    appendImage(info.path,info.width,info.height,'full-map-image',m.name+'地图全貌');
    appendRoarOverlay();
    const markers = nav.portals[state.selected] || [];
    pointGroups = Core.groupPoints(markers.map(p => ({id:p.to,x:p.left*info.width,y:p.top*info.height,type:1})));
    pointGroups.forEach((group,i) => {
      const button = document.createElement('button'), name = byId.get(group.ids[0]).name;
      button.className='portal-marker'; button.dataset.group=String(i); button.style.cssText=`left:${group.x}px;top:${group.y}px`;
      button.setAttribute('aria-label','传送到'+name+(group.ids.length>1?'等 '+group.ids.length+' 张地图':''));
      button.innerHTML=`↑<span class="marker-label">${escape(name)}</span>`; worldLayer.append(button);
    });
    sceneBounds={x:-25,y:-25,width:info.width+50,height:info.height+50};
    $('canvas-title').textContent=m.name; $('canvas-subtitle').textContent=`地图 ${m.id} · ${markers.length} 个来源传送标记 · 点击传送点继续浏览`;
    $('region-exits').hidden=true;
  }
  function renderCanvas({preserve=false,focus=false}={}) {
    worldLayer.replaceChildren(); activeImage=null; pointGroups=[]; $('map-tooltip').hidden=true; $('point-picker').hidden=true; $('canvas-message').hidden=true;
    document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===state.view)));
    $('world-select-label').hidden=state.view!=='world'; $('related-label').hidden=state.view!=='region'; $('lines-label').hidden=state.view!=='region';
    $('show-related').checked=state.related; $('show-lines').checked=state.lines; $('show-related').disabled=scenes.get(state.scene).kind==='schematic';
    $('minimap-wrap').hidden=state.view!=='region';
    const roarActive = state.view === 'full' && !!roarGeometry();
    $('roar-caption').hidden = !roarActive;
    $('roar-caption').classList.toggle('range-hidden',!showRoarRange);
    if (roarActive) $('roar-caption-status').textContent = roarSpots.get(state.selected).status + (showRoarRange ? ' · 未实测命中' : ' · 范围已隐藏');
    if(state.view==='region')renderRegion();else if(state.view==='world')renderWorld();else renderFull();
    worldLayer.querySelectorAll('img').forEach(image=>image.addEventListener('error',()=>{image.style.opacity='.2';}, {once:true}));
    if(!preserve){if(focus&&state.view==='region')locate();else fit();}else paint();
    saveHash();
  }
  function fitBounds(box,cap=2) {
    const w=viewport.clientWidth,h=viewport.clientHeight;if(!w||!h)return;
    camera.scale=Math.min((w-54)/box.width,(h-70)/box.height,cap);camera.scale=Math.max(.025,camera.scale);
    camera.x=(w-box.width*camera.scale)/2-box.x*camera.scale;camera.y=(h-box.height*camera.scale)/2-box.y*camera.scale+12;paint();
  }
  function fit(){fitBounds(sceneBounds,state.view==='region'?1.1:2);}
  function locate(){
    if(state.view==='region'){
      const n=nodeById.get(state.selected);if(!n)return;
      camera.scale=Math.min(.9,viewport.clientWidth/(n.width*2.6),viewport.clientHeight/(n.height*2.7));camera.scale=Math.max(.15,camera.scale);
      camera.x=viewport.clientWidth/2-(n.x+n.width/2)*camera.scale;camera.y=viewport.clientHeight/2-(n.y+n.height/2)*camera.scale;paint();
    }else if(state.view==='world'){
      const p=nav.world_positions[state.selected];if(!p){toast('该地图没有独立世界坐标，可在区域连线中查看关联位置');return;}
      if(state.world!==p.world){state.world=p.world;renderCanvas();}else fit();
    }else fit();
  }
  function zoom(factor,cx=viewport.clientWidth/2,cy=viewport.clientHeight/2){const next=Math.max(.025,Math.min(5,camera.scale*factor));camera.x=cx-(cx-camera.x)*next/camera.scale;camera.y=cy-(cy-camera.y)*next/camera.scale;camera.scale=next;paint();}
  function paint(){
    worldLayer.style.transform=`translate(${camera.x}px,${camera.y}px) scale(${camera.scale})`;worldLayer.style.setProperty('--camera-scale',camera.scale);
    worldLayer.classList.toggle('zoomed-out',camera.scale<.65);worldLayer.classList.toggle('far-out',camera.scale<.23);
    $('zoom-label').textContent=Math.round(camera.scale*100)+'%';viewport.scrollLeft=0;viewport.scrollTop=0;
    if(!paintFrame)paintFrame=requestAnimationFrame(()=>{paintFrame=0;drawMinimap();});
  }
  let minimapTransform={scale:1,x:0,y:0};
  function drawMinimap(){
    const c=$('minimap'),ctx=c.getContext('2d'),b=sceneBounds,s=Math.min((c.width-14)/b.width,(c.height-14)/b.height),ox=(c.width-b.width*s)/2-b.x*s,oy=(c.height-b.height*s)/2-b.y*s;
    minimapTransform={scale:s,x:ox,y:oy};ctx.clearRect(0,0,c.width,c.height);ctx.fillStyle='#102334';ctx.fillRect(0,0,c.width,c.height);
    const routed=routeSet();for(const n of displayedNodes){ctx.fillStyle=String(n.id)===state.selected?'#91cfe9':routed.has(String(n.id))?'#e8c88f':n.position_kind==='schematic'?'#8e806b':'#446a80';ctx.fillRect(n.x*s+ox,n.y*s+oy,Math.max(2,n.width*s),Math.max(2,n.height*s));}
    ctx.strokeStyle='#e3f3fd';ctx.lineWidth=1;ctx.strokeRect((-camera.x/camera.scale)*s+ox,(-camera.y/camera.scale)*s+oy,viewport.clientWidth/camera.scale*s,viewport.clientHeight/camera.scale*s);
  }
  function selectMap(id,{view=state.view,focus=true,push=true}={}){
    id=String(id);if(!byId.has(id))return;const oldScene=state.scene,oldView=state.view;
    if (id !== state.selected) cityOverride = null;
    state.selected=id;state.scene=nav.membership[id];state.view=view;
    if(view==='world'&&nav.world_positions[id])state.world=nav.world_positions[id].world;
    if(nodeById.get(id).position_kind==='schematic')state.related=true;
    saveHash(push);renderSidebar();renderInspector();renderCanvas({preserve:!focus&&oldScene===state.scene&&oldView===state.view,focus});
    $('selection-status').textContent='已选择'+byId.get(id).name+'，'+scenes.get(state.scene).name;
  }
  function selectScene(key,target){if(!scenes.has(key))return;state.favorites=false;selectMap(target&&byId.has(target)?target:String(scenes.get(key).root),{view:'region',focus:false});fit();}
  function setView(view){if(view==='world')state.world=worldFor(state.selected)||'WorldMap';state.view=view;saveHash(true);renderCanvas({focus:view==='region'});}
  function showGroup(i){
    const group=pointGroups[i];if(!group)return;
    if(state.view==='world'&&worlds.get(state.world).is_overview){selectScene(overviewScene(group));return;}
    if(group.ids.length===1){selectMap(group.ids[0],{view:state.view==='full'?'full':'region'});return;}
    $('point-picker-title').textContent=group.ids.length+' 张地图共用此位置';
    $('point-picker-list').innerHTML=group.ids.map(id=>`<button data-map="${id}">${escape(byId.get(id).name)}<small>${id} · ${escape(byId.get(id).region)}</small></button>`).join('');$('point-picker').hidden=false;
  }
  function activateCanvas(target){const e=target.closest('[data-map],[data-group],[data-scene]');if(!e)return;if(e.dataset.map!==undefined)selectMap(e.dataset.map,{focus:false});else if(e.dataset.group!==undefined)showGroup(Number(e.dataset.group));else if(e.dataset.scene)selectScene(e.dataset.scene,e.dataset.targetMap);}

  const pointers=new Map();let gesture=null,pinch=null,lastTap=null;
  function isHud(target){return !!target.closest('.canvas-tools,.minimap-wrap,.point-picker,.mobile-details');}
  viewport.addEventListener('pointerdown',e=>{
    if(isHud(e.target)||(e.pointerType==='mouse'&&e.button!==0))return;
    viewport.setPointerCapture(e.pointerId);pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    gesture={id:e.pointerId,x:e.clientX,y:e.clientY,baseX:camera.x,baseY:camera.y,target:e.target,moved:false};
    if(pointers.size===2){const[a,b]=[...pointers.values()];pinch={distance:Math.hypot(a.x-b.x,a.y-b.y),x:(a.x+b.x)/2,y:(a.y+b.y)/2};gesture.moved=true;}
  });
  viewport.addEventListener('pointermove',e=>{
    if(!pointers.has(e.pointerId))return;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    if(pointers.size===2&&pinch){const[a,b]=[...pointers.values()],distance=Math.hypot(a.x-b.x,a.y-b.y),x=(a.x+b.x)/2,y=(a.y+b.y)/2,r=viewport.getBoundingClientRect();zoom(distance/Math.max(1,pinch.distance),pinch.x-r.left,pinch.y-r.top);camera.x+=x-pinch.x;camera.y+=y-pinch.y;pinch={distance,x,y};paint();}
    else if(gesture&&gesture.id===e.pointerId){const dx=e.clientX-gesture.x,dy=e.clientY-gesture.y;if(Math.hypot(dx,dy)>5)gesture.moved=true;if(gesture.moved){camera.x=gesture.baseX+dx;camera.y=gesture.baseY+dy;viewport.classList.add('dragging');$('map-tooltip').hidden=true;paint();}}
  });
  function endPointer(e,cancel=false){
    const completed=gesture;pointers.delete(e.pointerId);pinch=null;gesture=null;viewport.classList.remove('dragging');
    if(viewport.hasPointerCapture(e.pointerId))viewport.releasePointerCapture(e.pointerId);
    if(!cancel&&completed&&!completed.moved&&pointers.size===0){const target=completed.target.closest('[data-map]'),id=target?.dataset.map,now=performance.now();if(id&&lastTap?.id===id&&now-lastTap.time<330){selectMap(id,{view:'full'});lastTap=null;}else{activateCanvas(completed.target);lastTap=id?{id,time:now}:null;}}
    if(pointers.size===1){const[id,p]=[...pointers][0];gesture={id,x:p.x,y:p.y,baseX:camera.x,baseY:camera.y,target:viewport,moved:true};}
  }
  viewport.addEventListener('pointerup',e=>endPointer(e));viewport.addEventListener('pointercancel',e=>endPointer(e,true));
  viewport.addEventListener('click',e=>{if(e.detail===0&&!isHud(e.target))activateCanvas(e.target);});
  viewport.addEventListener('wheel',e=>{if(isHud(e.target))return;e.preventDefault();const r=viewport.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top);},{passive:false});
  viewport.addEventListener('keydown',e=>{
    if(e.target.closest('input,select'))return;
    if(['+','=','-','0','ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))e.preventDefault();
    if(e.key==='+'||e.key==='=')zoom(1.25);if(e.key==='-')zoom(.8);if(e.key==='0')fit();
    if(e.key==='ArrowLeft')camera.x+=50;if(e.key==='ArrowRight')camera.x-=50;if(e.key==='ArrowUp')camera.y+=50;if(e.key==='ArrowDown')camera.y-=50;paint();
  });
  worldLayer.addEventListener('pointerover',e=>{if(gesture)return;const b=e.target.closest('[data-map],[data-group]');if(!b)return;let ids=b.dataset.map!==undefined?[b.dataset.map]:pointGroups[Number(b.dataset.group)]?.ids||[];if(!ids.length)return;
    $('map-tooltip').innerHTML=ids.slice(0,4).map(id=>`<div>${escape(byId.get(id).name)}<small>${id} · ${escape(byId.get(id).region)}</small></div>`).join('')+(ids.length>4?`<small>以及另外 ${ids.length-4} 张地图</small>`:'');
    if(b.classList.contains('overview-marker'))$('map-tooltip').innerHTML=`点击进入${escape(scenes.get(overviewScene(pointGroups[Number(b.dataset.group)])).name)}区域图`;
    const r=viewport.getBoundingClientRect();$('map-tooltip').style.left=Math.max(8,Math.min(e.clientX-r.left+16,viewport.clientWidth-270))+'px';$('map-tooltip').style.top=Math.max(8,Math.min(e.clientY-r.top+16,viewport.clientHeight-160))+'px';$('map-tooltip').hidden=false;
  });
  worldLayer.addEventListener('pointerout',e=>{if(!e.target.closest('[data-map],[data-group]')?.contains(e.relatedTarget))$('map-tooltip').hidden=true;});
  $('minimap').addEventListener('click',e=>{const r=e.currentTarget.getBoundingClientRect(),t=minimapTransform,x=((e.clientX-r.left)*180/r.width-t.x)/t.scale,y=((e.clientY-r.top)*114/r.height-t.y)/t.scale;camera.x=viewport.clientWidth/2-x*camera.scale;camera.y=viewport.clientHeight/2-y*camera.scale;paint();});
  $('zoom-in').addEventListener('click',()=>zoom(1.25));$('zoom-out').addEventListener('click',()=>zoom(.8));$('fit-all').addEventListener('click',fit);$('locate-selected').addEventListener('click',locate);
  new ResizeObserver(()=>{if(state.view==='region')locate();else fit();}).observe(viewport);

  function renderRouteResult(){
    $('route-steps').innerHTML=state.route.map(id=>`<li><button data-map="${id}">${escape(byId.get(id).name)}<small>${escape(scenes.get(nav.membership[id]).name)} · ${id}</small></button></li>`).join('');
    $('route-summary').textContent=state.route.length ? state.route.length===1?'起点和终点是同一地图':`${state.route.length-1} 次传送 · ${state.route.length} 张地图` : state.from&&state.to?'资料中没有连续路线，可查看两地的区域位置。':'还没有选择完整的起终点';
    $('clear-route').hidden=!(state.from||state.to);
  }
  function calculateRoute(){
    const from=Core.resolveMap(index,$('route-from').value),to=Core.resolveMap(index,$('route-to').value);state.route=[];
    if(!from||!to){state.from=from;state.to=to;renderRouteResult();$('route-summary').textContent='请选择有效地图；同名地图请带上编号。';renderCanvas({preserve:true});return;}
    state.from=from;state.to=to;state.route=Core.shortestPath(index,from,to)||[];$('route-from').value=label(from);$('route-to').value=label(to);renderRouteResult();
    selectMap(to,{view:'region'});setInspector('route');
    const local=displayedNodes.filter(n=>state.route.includes(String(n.id)));
    if(local.length>1)fitBounds(Core.bounds(local,140),.9);
  }
  function setEndpoint(which,id){state[which]=String(id);$('route-'+which).value=label(id);setInspector('route',true);if(state.from&&state.to)calculateRoute();else renderRouteResult();saveHash();}
  $('route-form').addEventListener('submit',e=>{e.preventDefault();calculateRoute();});
  $('city-origin').addEventListener('change',()=>{cityOverride=$('city-origin').value==='auto'?null:$('city-origin').value;renderCityRoute();});
  $('city-route-steps').addEventListener('click',e=>{const b=e.target.closest('[data-map]');if(b){selectMap(b.dataset.map,{view:'region'});setInspector('detail');}});
  $('show-city-route').addEventListener('click',()=>{
    const route=currentCityRoute;if(!route||(!route.path&&route.status!=='partial'))return;
    const to=route.path?route.target:route.reference;
    $('route-from').value=label(route.origin);$('route-to').value=label(to);calculateRoute();
    if(route.status==='partial')toast('当前显示到'+byId.get(to).name+'的已知可达部分');
  });
  $('set-start').addEventListener('click',()=>setEndpoint('from',state.selected));$('set-end').addEventListener('click',()=>setEndpoint('to',state.selected));
  $('use-current-from').addEventListener('click',()=>setEndpoint('from',state.selected));$('use-current-to').addEventListener('click',()=>setEndpoint('to',state.selected));
  $('swap-route').addEventListener('click',()=>{const v=$('route-from').value;$('route-from').value=$('route-to').value;$('route-to').value=v;calculateRoute();});
  $('clear-route').addEventListener('click',()=>{state.from=null;state.to=null;state.route=[];$('route-from').value='';$('route-to').value='';renderRouteResult();renderCanvas({preserve:true});});
  $('route-steps').addEventListener('click',e=>{const b=e.target.closest('[data-map]');if(b)selectMap(b.dataset.map,{view:'region'});});
  $('map-options').innerHTML=maps.map(m=>`<option value="${escape(label(m.id))}"></option>`).join('');

  function closeSearch(){$('search-panel').hidden=true;$('search').setAttribute('aria-expanded','false');}
  function renderSearch(){const words=norm($('search').value).split(' ').filter(Boolean);if(!words.length){closeSearch();return;}
    const results=maps.filter(m=>words.every(word=>searchable.get(String(m.id)).includes(word)));
    $('search-summary').textContent=`找到 ${results.length} 张地图`+(results.length>40?' · 显示前 40 张，请补充关键词':'');
    $('search-results').innerHTML=results.length?results.slice(0,40).map(m=>`<button role="option" aria-selected="false" data-map="${m.id}"><span>${escape(m.name)}<small>${escape(m.region)}</small></span><span class="result-id">${m.id}</span></button>`).join(''):'<div class="empty-copy">没有匹配地图，试试地区名或地图编号。</div>';
    $('search-panel').hidden=false;$('search').setAttribute('aria-expanded','true');
  }
  let searchTimer,composing=false;
  $('search').addEventListener('compositionstart',()=>composing=true);$('search').addEventListener('compositionend',()=>{composing=false;renderSearch();});
  $('search').addEventListener('input',()=>{clearTimeout(searchTimer);if(!composing)searchTimer=setTimeout(renderSearch,100);});
  $('search').addEventListener('focus',()=>{if($('search').value)renderSearch();});
  $('search').addEventListener('keydown',e=>{if(e.key==='ArrowDown'){$('search-results').querySelector('button')?.focus();e.preventDefault();}if(e.key==='Escape')closeSearch();});
  $('search-results').addEventListener('keydown',e=>{const list=[...$('search-results').querySelectorAll('button')],i=list.indexOf(document.activeElement);if(e.key==='ArrowDown'){list[Math.min(i+1,list.length-1)]?.focus();e.preventDefault();}if(e.key==='ArrowUp'){if(i>0)list[i-1].focus();else $('search').focus();e.preventDefault();}if(e.key==='Escape'){closeSearch();$('search').focus();}});
  $('search-results').addEventListener('click',e=>{const b=e.target.closest('[data-map]');if(b){selectMap(b.dataset.map,{view:'region'});setInspector('detail');closeSearch();$('search').value='';}});
  document.addEventListener('pointerdown',e=>{if(!e.target.closest('.search-shell'))closeSearch();});
  document.addEventListener('keydown',e=>{if(e.key==='/'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)){e.preventDefault();$('search').focus();}if(e.key==='Escape'){$('point-picker').hidden=true;closeSearch();}});
  function toggleFavorites(){state.favorites=!state.favorites;state.sidebar='maps';renderSidebar();if(innerWidth<=960){const ids=[...favorites];$('point-picker-title').textContent='收藏的地图';$('point-picker-list').innerHTML=ids.length?ids.map(id=>`<button data-map="${id}">${escape(byId.get(id).name)}<small>${id}</small></button>`).join(''):'<p class="empty-copy">暂无收藏，请在地图详情中点击收藏。</p>';$('point-picker').hidden=!state.favorites;}}
  $('favorites-toggle').addEventListener('click',toggleFavorites);
  $('bookmark').addEventListener('click',()=>{if(favorites.has(state.selected))favorites.delete(state.selected);else favorites.add(state.selected);let saved=true;try{localStorage.setItem(storageKey,JSON.stringify([...favorites]));}catch(_){saved=false;}renderInspector();renderSidebar();toast(saved?(favorites.has(state.selected)?'已收藏地图':'已取消收藏'):'当前浏览器限制存储，收藏仅在本次打开期间保留');});
  $('regions-tab').addEventListener('click',()=>{state.sidebar='regions';state.favorites=false;renderSidebar();});$('maps-tab').addEventListener('click',()=>{state.sidebar='maps';state.favorites=false;renderSidebar();});
  $('region-list').addEventListener('click',e=>{const b=e.target.closest('[data-scene]');if(b)selectScene(b.dataset.scene);});
  $('scene-select').addEventListener('change',()=>selectScene($('scene-select').value));
  if (roarSpots.size && Roar) {
    $('roar-select').innerHTML = '<option value="">9处站位参考</option>' + [...roarSpots.values()].map(s => `<option value="${s.map_id}">${escape(s.name)}</option>`).join('');
  } else {
    $('roar-select').innerHTML = '<option value="">站位资料未加载</option>'; $('roar-select').disabled = true;
  }
  $('roar-select').addEventListener('change',()=>{const id=$('roar-select').value;if(!roarSpots.has(id)){$('roar-select').value=roarSpots.has(state.selected)?state.selected:'';return;}selectMap(id,{view:'full'});focusRoar();});
  $('roar-focus').addEventListener('click',focusRoar);
  $('roar-range').addEventListener('change',()=>{showRoarRange=$('roar-range').checked;if(state.view!=='full'){focusRoar();}else renderCanvas({preserve:true});});
  for(const id of ['map-list','connections','region-exits','point-picker-list'])$(id).addEventListener('click',e=>{const b=e.target.closest('[data-map]');if(b){selectMap(b.dataset.map,{view:state.view==='full'?'full':'region'});$('point-picker').hidden=true;}});
  document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>setView(b.dataset.view)));
  $('detail-preview').addEventListener('click',()=>setView('full'));$('on-region').addEventListener('click',()=>setView('region'));$('on-world').addEventListener('click',()=>setView('world'));
  $('world-select').innerHTML=nav.worlds.map(w=>`<option value="${w.key}">${escape(w.name)}</option>`).join('');
  $('world-select').addEventListener('change',()=>{state.world=$('world-select').value;saveHash(true);renderCanvas();});
  $('all-worlds').addEventListener('click',e=>{e.preventDefault();state.view='world';state.world='WorldMap';saveHash(true);renderCanvas();});
  $('show-related').addEventListener('change',()=>{state.related=$('show-related').checked;if(!state.related&&nodeById.get(state.selected).position_kind==='schematic'){state.selected=String(scenes.get(state.scene).root);renderInspector();}renderCanvas({preserve:true});});
  $('show-lines').addEventListener('change',()=>{state.lines=$('show-lines').checked;renderCanvas({preserve:true});});
  $('close-point-picker').addEventListener('click',()=>$('point-picker').hidden=true);
  $('detail-tab').addEventListener('click',()=>setInspector('detail'));$('route-tab').addEventListener('click',()=>setInspector('route'));
  $('show-route').addEventListener('click',()=>{if(!state.from){state.from=state.selected;$('route-from').value=label(state.from);}setInspector('route',true);renderRouteResult();saveHash();});
  $('mobile-details').addEventListener('click',()=>setInspector('detail',true));
  let historyFrame=0;function restoreHistory(){if(!new URLSearchParams(location.hash.slice(1)).has('map')&&!new URLSearchParams(location.hash.slice(1)).has('view'))return;cancelAnimationFrame(historyFrame);historyFrame=requestAnimationFrame(()=>{readHash();renderSidebar();renderInspector();renderRouteResult();setInspector(state.from&&state.to?'route':'detail');renderCanvas({focus:state.view==='region'});});}
  window.addEventListener('hashchange',restoreHistory);window.addEventListener('popstate',restoreHistory);
  readHash();renderSidebar();renderInspector();renderRouteResult();renderCanvas({focus:state.view==='region'});
  if(state.from&&state.to)setInspector('route');
})();
