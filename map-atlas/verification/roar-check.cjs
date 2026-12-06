const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const root = path.resolve(__dirname,'..'), Core = require('../roar-core.js');
const read = file => JSON.parse(fs.readFileSync(path.join(root,file),'utf8'));
const data = read('data/roar-spots.json'), maps = new Map(read('data/maps.json').maps.map(m=>[m.id,m]));
const nodes = Object.assign({},...read('data/layouts.json').map(l=>l.data.nodes));
const checks=[];
function check(name,fn){fn();checks.push({name,pass:true});}
function near(a,b){assert(Math.abs(a-b)<1e-8,`${a} != ${b}`);}
check('Exactly the nine researched maps, with no extra candidates',()=>assert.deepEqual(data.spots.map(s=>s.map_id).sort(),[211040001,211040100,107000400,100040106,101030105,105040306,200070000,200010131,200010301].sort()));
check('Evidence boundaries and original source URLs survive integration',()=>{assert.equal(data.spots.filter(s=>s.evidence==='live-video').length,3);assert.equal(data.spots.filter(s=>s.evidence==='prelaunch-demo').length,6);assert.equal(data.spots.find(s=>s.map_id===107000400).map_identity,'inferred');for(const s of data.spots){assert.equal(new URL(s.video_url).hostname,'www.bilibili.com');assert.equal(new URL(s.map_source).hostname,'mxdzlk.com');assert.equal(s.position_method,'manual-landmark-approximation');}});
check('Range is asymmetric vertically: 800 wide, 600 high, level 30',()=>{assert.equal(data.skill.level,30);assert.deepEqual(data.skill.range,{left:-400,right:400,top:-350,bottom:250});assert.equal(data.skill.max_targets,15);});
check('Every render size matches the existing source layout, not the thumbnail',()=>{for(const s of data.spots){const r=nodes[s.map_id].render;assert.equal(s.render_width,r.render_width);assert.equal(s.render_height,r.render_height);assert(Core.geometry(s,maps.get(s.map_id).images.full,data.skill.range));}});
check('King Crown landmark remains at the reviewed half-image point',()=>{const s=data.spots.find(s=>s.map_id===211040001),g=Core.geometry(s,maps.get(s.map_id).images.full,data.skill.range);near(g.anchor.x,660);near(g.anchor.y,444);near(g.rect.y,269);near(g.rect.height,300);});
check('Independent x/y scaling correctly handles odd render dimensions',()=>{const s={x:500,y:700,render_width:1001,render_height:1501},g=Core.geometry(s,{width:501,height:751},data.skill.range);near(g.anchor.x,500*501/1001);near(g.anchor.y,700*751/1501);near(g.rect.width,800*501/1001);near(g.rect.height,600*751/1501);});
check('Changing image resolution preserves the same normalized position and bounds',()=>{for(const s of data.spots){const im=maps.get(s.map_id).images.full,a=Core.geometry(s,im,data.skill.range),b=Core.geometry(s,{width:im.width*1.3,height:im.height*1.3},data.skill.range);for(const k of ['x','y','width','height'])near(b.rect[k],a.rect[k]*1.3);}});
check('Invalid or missing coordinate data cannot invent an overlay',()=>{const s=data.spots[0],im=maps.get(s.map_id).images.full,r=data.skill.range;for(const v of [null,{...s,render_width:0},{...s,x:NaN},{...s,y:-1},{...s,x:s.render_width+1}])assert.equal(Core.geometry(v,im,r),null);assert.equal(Core.geometry(s,im,{...r,right:-401}),null);});
check('Offline JavaScript data exactly matches JSON',()=>assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'data/roar-spots.js'),'utf8').replace(/^window.MAP_ROAR_SPOTS = /,'').trim().replace(/;$/,'')),data));
const report={result:'pass',checks,maps:data.spots.length};
fs.writeFileSync(path.join(__dirname,'roar-check.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
