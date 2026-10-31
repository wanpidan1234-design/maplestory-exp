(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AtlasNavigation = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function createIndex(maps, navigation) {
    const byId = new Map(maps.map(m => [String(m.id), m]));
    const scenes = new Map(navigation.scenes.map(s => [s.key, s]));
    const outgoing = new Map(maps.map(m => [String(m.id), []]));
    const incoming = new Map(maps.map(m => [String(m.id), []]));
    for (const arc of navigation.arcs) {
      const from = String(arc.from), to = String(arc.to);
      if (from === to || !byId.has(from) || !byId.has(to)) continue;
      outgoing.get(from).push(to); incoming.get(to).push(from);
    }
    for (const list of [...outgoing.values(), ...incoming.values()]) list.sort((a, b) => Number(a) - Number(b));
    return { byId, scenes, outgoing, incoming, navigation };
  }
  function shortestPath(index, from, to) {
    from = String(from); to = String(to);
    if (!index.byId.has(from) || !index.byId.has(to)) return null;
    const previous = new Map([[from, null]]), queue = [from];
    for (let i = 0; i < queue.length; i++) {
      const current = queue[i];
      if (current === to) {
        const path = [];
        for (let p = to; p !== null; p = previous.get(p)) path.push(p);
        return path.reverse();
      }
      for (const next of index.outgoing.get(current)) if (!previous.has(next)) { previous.set(next, current); queue.push(next); }
    }
    return null;
  }
  function bounds(items, padding = 80) {
    if (!items.length) return { x: 0, y: 0, width: 640, height: 470 };
    const minX = Math.min(...items.map(n => n.x)), minY = Math.min(...items.map(n => n.y));
    const maxX = Math.max(...items.map(n => n.x + (n.width || 0))), maxY = Math.max(...items.map(n => n.y + (n.height || 0)));
    return { x: minX - padding, y: minY - padding, width: Math.max(1, maxX - minX + padding * 2), height: Math.max(1, maxY - minY + padding * 2) };
  }
  function groupPoints(points) {
    const groups = new Map();
    for (const p of points) {
      const key = p.x + ':' + p.y;
      if (!groups.has(key)) groups.set(key, { key, x: p.x, y: p.y, ids: [], type: p.type });
      if (!groups.get(key).ids.includes(String(p.id))) groups.get(key).ids.push(String(p.id));
    }
    return [...groups.values()];
  }
  function resolveMap(index, value) {
    const text = String(value).trim();
    if (index.byId.has(text)) return text;
    const id = text.match(/(?:#|·\s*)(\d+)$/)?.[1];
    if (id && index.byId.has(id)) return id;
    const matches = [...index.byId.values()].filter(m => m.name === text);
    return matches.length === 1 ? String(matches[0].id) : null;
  }
  function mainCityRoute(index, cityData, mapId, chosenCity) {
    mapId = String(mapId);
    const record = cityData.defaults[mapId];
    const origin = String(chosenCity ?? record?.city_id ?? '');
    if (!record || !index.byId.has(mapId) || !cityData.cities.some(c => String(c.id) === origin)) {
      return { status:'unknown', origin:null, target:mapId, path:null, approach:[], reference:null };
    }
    const path = shortestPath(index,origin,mapId);
    if (path) return { status:path.length === 1 ? 'at-city' : 'connected', origin, target:mapId, path, approach:[], reference:null };
    // A reachable return-side reference is useful, but is NOT a forward route.
    // Traverse only recorded directions from the target to find that reference;
    // never reverse its edges or concatenate them into a claimed arrival path.
    const fromCity = new Map([[origin,null]]), cityQueue = [origin];
    for (let i=0;i<cityQueue.length;i++) for (const next of index.outgoing.get(cityQueue[i])) {
      if (!fromCity.has(next)) { fromCity.set(next,cityQueue[i]); cityQueue.push(next); }
    }
    const seen = new Set([mapId]), returnQueue = [mapId];
    for (let i=0;i<returnQueue.length;i++) {
      const current = returnQueue[i];
      if (fromCity.has(current)) {
        const approach=[]; for(let p=current;p!==null;p=fromCity.get(p))approach.push(p); approach.reverse();
        if (approach.length>1) return {status:'partial',origin,target:mapId,path:null,approach,reference:current};
        continue;
      }
      for(const next of index.outgoing.get(current))if(!seen.has(next)){seen.add(next);returnQueue.push(next);}
    }
    return { status:'unlinked', origin, target:mapId, path:null, approach:[], reference:null };
  }
  return { createIndex, shortestPath, bounds, groupPoints, resolveMap, mainCityRoute };
});
