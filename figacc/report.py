"""One self-contained HTML report per run: clause input, tool graph, intermediate results, 3D view.

Everything is inlined (three.js, model meshes, figures, results), so the file opens offline.
"""

from __future__ import annotations

import base64
import html
import json
import mimetypes
from pathlib import Path

from .graph import RuleGraph, Trace
from .model import Model


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if hasattr(obj, "item"):
        return obj.item()
    return obj


def clause_payload(clause: dict, graph: RuleGraph, trace: Trace, limitations: str = "", transcript=None, text_key="text") -> dict:
    figs = []
    for f, p in zip(clause.get("figures", []), clause.get("figure_paths", [])):
        if Path(p).exists() and p.name in graph.meta.get("figures", [p.name]):
            mime = mimetypes.guess_type(p.name)[0] or "image/png"
            figs.append({"caption": f["caption"], "src": f"data:{mime};base64,{base64.b64encode(Path(p).read_bytes()).decode()}"})
    return _jsonable(
        {
            "id": clause["id"],
            "title": clause["title"],
            "text": clause[text_key].strip(),
            "figures": figs,
            "graph": graph.to_json(),
            "results": trace.results,
            "summaries": trace.summaries,
            "errors": trace.errors,
            "limitations": limitations,
            "transcript": transcript or [],
        }
    )


VENDOR = Path(__file__).parent / "vendor"


def _importmap() -> str:
    """three.js (MIT) is inlined as data: URLs so the report works offline and behind proxies."""

    def data_url(name):
        return "data:text/javascript;base64," + base64.b64encode((VENDOR / name).read_bytes()).decode()

    return json.dumps({"imports": {"three": data_url("three.module.min.js"), "three/orbit": data_url("OrbitControls.js")}})


def write_report(path: str | Path, model: Model, clauses: list[dict]) -> None:
    data = {"model": Path(model.path).name, "meshes": model.mesh_payload(), "clauses": clauses}
    blob = json.dumps(_jsonable(data), ensure_ascii=False).replace("</", "<\\/")
    Path(path).write_text(TEMPLATE.replace("__IMPORTMAP__", _importmap()).replace("__DATA__", blob).replace("__TITLE__", html.escape(f"FigureACC - {Path(model.path).name}")), encoding="utf-8")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1f;--mute:#6b6b70;--line:#e3e3e0;--pass:#1f9d55;--fail:#d64545;--na:#9a9aa0;
--select:#3d6fd9;--filter:#8a5cd6;--compute:#d98a1f;--check:#1f9d8a}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;color:var(--ink);background:var(--bg)}
header{padding:14px 20px;border-bottom:1px solid var(--line);background:var(--card);display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header h1{font-size:16px;margin:0}header .tabs button{border:1px solid var(--line);background:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;margin-right:6px}
header .tabs button.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;color:#fff}
main{display:grid;grid-template-columns:minmax(320px,1fr) minmax(420px,1.25fr);gap:14px;padding:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;overflow:auto}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mute);margin:0 0 8px}
.clause{white-space:pre-wrap;font-family:Georgia,serif;font-size:14px}
.figs{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}.figs figure{margin:0;max-width:260px}
.figs img{max-width:100%;border:1px solid var(--line);border-radius:6px;background:#fff}.figs figcaption{font-size:12px;color:var(--mute)}
#graph svg{width:100%;height:auto}#graph .node{cursor:pointer}#graph .node rect{rx:8;fill:#fff;stroke-width:2}
#graph .node.sel rect{fill:#fff8e6}#graph text{font-size:11px;fill:var(--ink)}#graph .t1{font-weight:600}
#viewer{height:460px;padding:0;position:relative}#viewer canvas{display:block;border-radius:10px}
#legend{position:absolute;left:10px;bottom:10px;background:#fffd;padding:6px 10px;border-radius:6px;font-size:12px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left}
tr.hl td{background:#fff3c4}code{font-size:12px;background:#f0f0ee;padding:1px 4px;border-radius:4px}
.kv{color:var(--mute)}.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px;white-space:pre-wrap}
details summary{cursor:pointer;color:var(--mute)}
.span2{grid-column:1/-1}
</style>
<script type="importmap">__IMPORTMAP__</script>
</head><body>
<header><h1>FigureACC rule check</h1><span class="kv" id="modelname"></span><div class="tabs" id="tabs"></div><span id="verdict"></span></header>
<main>
 <section class="card"><h2>Input: clause</h2><div id="ctitle" style="font-weight:600;margin-bottom:6px"></div><div class="clause" id="ctext"></div><div class="figs" id="figs"></div></section>
 <section class="card" id="viewer"><div id="legend"><span style="color:var(--fail)">&#9632;</span> fail &nbsp;<span style="color:var(--pass)">&#9632;</span> pass &nbsp;<span style="color:#f0b400">&#9632;</span> selected node</div></section>
 <section class="card span2" id="graph"><h2>Agent tool composition = rule representation (click a node)</h2><div id="gsvg"></div></section>
 <section class="card"><h2>Node detail</h2><div id="ndetail" class="kv">Click a node in the graph.</div></section>
 <section class="card"><h2>Verdict and reasoning</h2><div id="reason"></div></section>
 <section class="card span2"><details><summary>Agent transcript</summary><div id="transcript" class="mono"></div></details></section>
</main>
<script type="module">
import * as THREE from 'three';
import {OrbitControls} from 'three/orbit';
const DATA = __DATA__;
const STAGES=['select','filter','relate','measure','construct','aggregate','check'];
const COLORS={select:'#3d6fd9',filter:'#8a5cd6',relate:'#c0569a',measure:'#d98a1f',construct:'#2a9fd6',aggregate:'#8c8c3a',check:'#1f9d8a'};
const SRC={figure:'#d6457a','text+figure':'#a855f7',text:'#3d6fd9',model_data:'#8a8a92',default:'#b0b0b8'};
const byId=Object.fromEntries(DATA.meshes.map(m=>[String(m.id),m]));
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
$('modelname').textContent='model: '+DATA.model;

// ---------- 3D
const host=$('viewer');const renderer=new THREE.WebGLRenderer({antialias:true});
renderer.setPixelRatio(devicePixelRatio);host.prepend(renderer.domElement);
const scene=new THREE.Scene();scene.background=new THREE.Color('#fbfbfa');
const camera=new THREE.PerspectiveCamera(40,1,0.05,500);camera.up.set(0,0,1);
const controls=new OrbitControls(camera,renderer.domElement);
scene.add(new THREE.HemisphereLight(0xffffff,0x888888,1.1));const dl=new THREE.DirectionalLight(0xffffff,1.1);dl.position.set(5,-8,12);scene.add(dl);
const meshes={};const box=new THREE.Box3();
for(const m of DATA.meshes){const g=new THREE.BufferGeometry();
 g.setAttribute('position',new THREE.Float32BufferAttribute(m.verts.map(v=>v/1000),3));g.setIndex(m.faces);g.computeVertexNormals();
 const mat=new THREE.MeshStandardMaterial({color:0xcfcfcf,transparent:true,opacity:m.class==='IfcSpace'?0.06:0.55,depthWrite:m.class!=='IfcSpace'});
 const mesh=new THREE.Mesh(g,mat);scene.add(mesh);meshes[m.id]=mesh;if(m.class!=='IfcSpace')box.expandByObject(mesh);}
const c=box.getCenter(new THREE.Vector3()),s=box.getSize(new THREE.Vector3()).length();
controls.target.copy(c);camera.position.set(c.x+s*0.2,c.y-s*0.9,c.z+s*0.8);
const overlay=new THREE.Group();scene.add(overlay);
function resize(){const w=host.clientWidth,h=host.clientHeight;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();}
addEventListener('resize',resize);resize();(function loop(){requestAnimationFrame(loop);controls.update();renderer.render(scene,camera);})();
function paint(statusById, highlight){
 for(const [id,mesh] of Object.entries(meshes)){const m=byId[id];let col=0xcfcfcf,op=m.class==='IfcSpace'?0.06:0.35;
  const st=statusById[id];if(st===true){col=0x1f9d55;op=0.9}else if(st===false){col=0xd64545;op=0.95}
  if(highlight&&highlight.has(Number(id))){col=st===undefined?0xf0b400:col;op=Math.max(op,m.class==='IfcSpace'?0.35:0.9)}
  mesh.material.color.setHex(col);mesh.material.opacity=op;}
}
function drawViz(res){overlay.clear();if(!res)return;const z=0.02;
 for(const g of Object.values(res.regions||{})){if(!g)continue;const polys=g.type==='Polygon'?[g.coordinates]:g.type==='MultiPolygon'?g.coordinates:[];
  for(const poly of polys)overlay.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(poly[0].map(([x,y])=>new THREE.Vector3(x/1000,y/1000,0.03))),new THREE.LineBasicMaterial({color:0x2a9fd6})));}
 if(!res.viz)return;
 for(const v of Object.values(res.viz)){
  if(v.circle){const [x,y,r]=v.circle.map(t=>t/1000);const pts=[];for(let i=0;i<=64;i++){const a=i/64*Math.PI*2;pts.push(new THREE.Vector3(x+r*Math.cos(a),y+r*Math.sin(a),z))}
   overlay.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),new THREE.LineBasicMaterial({color:0x1d4ed8})));}
  if(v.line){const [x1,y1,x2,y2]=v.line.map(t=>t/1000);overlay.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x1,y1,0.45),new THREE.Vector3(x2,y2,0.45)]),new THREE.LineBasicMaterial({color:0x1d4ed8})));}
 }}

// ---------- clause tabs
let cur=0;
function label(id){const m=byId[String(id)];return m?`${m.name||m.class}`:'#'+id}
function verdictOf(cl){const out=cl.graph.outputs.map(o=>cl.results[o]).filter(Boolean);let f=0,p=0,n=0;
 for(const r of out)for(const v of Object.values(r.results)){if(v.pass===false)f++;else if(v.pass===true)p++;else n++;}return {f,p,n};}
function statusMap(cl){const st={};for(const o of cl.graph.outputs){const r=cl.results[o];if(!r)continue;for(const [id,v] of Object.entries(r.results)){if(v.pass===false)st[id]=false;else if(v.pass===true&&st[id]!==false)st[id]=true;}}return st;}
function show(i){cur=i;const cl=DATA.clauses[i];
 [...$('tabs').children].forEach((b,j)=>b.classList.toggle('on',j===i));
 const v=verdictOf(cl);$('verdict').innerHTML=`<span class="badge" style="background:var(--fail)">${v.f} fail</span> <span class="badge" style="background:var(--pass)">${v.p} pass</span>`+(v.n?` <span class="badge" style="background:var(--na)">${v.n} n/a</span>`:'');
 $('ctitle').textContent=`${cl.id} - ${cl.title}`;$('ctext').textContent=cl.text;
 $('figs').innerHTML=cl.figures.length?cl.figures.map(f=>`<figure><img src="${f.src}"><figcaption>${esc(f.caption)}</figcaption></figure>`).join(''):'<span class="kv">No figure given to the agent.</span>';
 drawGraph(cl);paint(statusMap(cl));const o0=cl.graph.nodes.find(n=>n.id===cl.graph.outputs[0]);const r0=cl.results[cl.graph.outputs[0]];drawViz(r0&&(r0.viz||r0.regions)?r0:o0?cl.results[o0.inputs[0]]:null);
 const outs=cl.graph.outputs.map(o=>cl.results[o]).filter(Boolean);
 let rows='';for(const r of outs)for(const [id,x] of Object.entries(r.results))rows+=`<tr data-id="${id}"><td>${esc(label(id))}</td><td>${esc(x.value??'-')} ${r.unit}</td><td>${r.threshold==null?esc(r.requirement):`${esc(r.operator)} ${r.threshold}${r.threshold_max!=null?' .. '+r.threshold_max:''}`}</td><td style="color:${x.pass?'var(--pass)':x.pass===false?'var(--fail)':'var(--na)'};font-weight:600">${x.pass?'PASS':x.pass===false?'FAIL':'N/A'}</td></tr>`;
 $('reason').innerHTML=`<table><tr><th>Element</th><th>Measured</th><th>Requirement</th><th></th></tr>${rows}</table>
  <p><b>Interpretation.</b> ${esc(cl.graph.interpretation)}</p><p><b>From the figure.</b> ${esc(cl.graph.figure_findings)}</p>${cl.limitations?`<p><b>Limitations.</b> ${esc(cl.limitations)}</p>`:''}
  <p class="kv">Model: ${esc(cl.graph.meta.backend)} / ${esc(cl.graph.meta.model)}; text variant: ${esc(cl.graph.meta.text_variant)}</p>`;
 $('transcript').textContent=cl.transcript.map(t=>t.role==='tool'?`[${t.node||''} ${t.name}] ${JSON.stringify(t.args)}\n   -> ${t.result??''}`:`[${t.role}] ${t.text}`).join('\n\n');
 $('ndetail').innerHTML='<span class="kv">Click a node in the graph.</span>';
}
function argText(n){return Object.entries(n.args).filter(([k])=>!['input','sources','targets','spaces','obstacles','containers','requirement'].includes(k)).map(([k,v])=>`${k}: ${v}`).join(', ')}
function drawGraph(cl){const nodes=cl.graph.nodes;const W=230,H=74,GX=40,GY=18;
 const cols={};nodes.forEach(n=>{(cols[n.stage]=cols[n.stage]||[]).push(n)});const used=STAGES.filter(s=>cols[s]);
 const pos={};used.forEach((st,ci)=>cols[st].forEach((n,ri)=>pos[n.id]={x:10+ci*(W+GX),y:30+ri*(H+GY)}));
 const maxRows=Math.max(1,...used.map(s=>cols[s].length));const width=Math.max(10+used.length*(W+GX),900),height=50+maxRows*(H+GY);
 let svg=`<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg"><defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#999"/></marker></defs>`;
 used.forEach((st,ci)=>svg+=`<text x="${10+ci*(W+GX)}" y="16" style="font-weight:600;fill:${COLORS[st]};text-transform:uppercase">${STAGES.indexOf(st)+1}. ${st}</text>`);
 for(const n of nodes)for(const i of n.inputs){const a=pos[i],b=pos[n.id];if(!a||!b)continue;
  const x1=a.x+W,y1=a.y+H/2,x2=b.x,y2=b.y+H/2;let d;
  if(x2-x1>GX+10||x2<=x1){const yb=Math.max(a.y,b.y)+H+GY/2;d=`M${x1},${y1} L${x1+14},${y1} L${x1+14},${yb} L${x2-14},${yb} L${x2-14},${y2} L${x2},${y2}`;}
  else d=`M${x1},${y1} C${(x1+x2)/2},${y1} ${(x1+x2)/2},${y2} ${x2},${y2}`;
  svg+=`<path d="${d}" fill="none" stroke="#999" stroke-width="1.5" marker-end="url(#ar)"/>`;}
 for(const n of nodes){const p=pos[n.id];const sum=(cl.errors[n.id]?'ERROR: '+cl.errors[n.id]:cl.summaries[n.id]||'').slice(0,34);
  const isOut=cl.graph.outputs.includes(n.id);
  svg+=`<g class="node" data-id="${n.id}" transform="translate(${p.x},${p.y})"><rect width="${W}" height="${H}" stroke="${COLORS[n.stage]}" ${isOut?'stroke-dasharray="0" style="stroke-width:3.5"':''}/>
   <text x="10" y="18" class="t1">${n.id} · ${esc(n.tool)}</text><text x="10" y="36">${esc(argText(n).slice(0,34))}</text><text x="10" y="56" style="fill:#555">${esc(sum)}</text></g>`;}
 $('gsvg').innerHTML=svg+'</svg>';
 $('gsvg').querySelectorAll('.node').forEach(g=>g.onclick=()=>pick(g.dataset.id));
}
function pick(nid){const cl=DATA.clauses[cur];const n=cl.graph.nodes.find(x=>x.id===nid);const r=cl.results[nid];
 $('gsvg').querySelectorAll('.node').forEach(g=>g.classList.toggle('sel',g.dataset.id===nid));
 let ids=new Set(),body='';
 if(r&&r.kind==='elements'){r.ids.forEach(i=>ids.add(i));body=`<p>${r.ids.length} elements</p><table>${r.ids.map(i=>`<tr><td>${esc(label(i))}</td><td class="kv">${esc(byId[i]?.class)}</td></tr>`).join('')}</table>`;}
 else if(r&&r.kind==='values'){Object.keys(r.values).forEach(i=>ids.add(Number(i)));body=`<table><tr><th>Element</th><th>Value (${r.unit})</th><th>Details</th></tr>${Object.entries(r.values).map(([i,v])=>`<tr><td>${esc(label(i))}</td><td>${v}</td><td class="mono">${esc(JSON.stringify(r.details[i]||{}))}</td></tr>`).join('')}</table>`;}
 else if(r&&r.kind==='checks'){Object.keys(r.results).forEach(i=>ids.add(Number(i)));body=`<p>${esc(r.requirement)}</p><table>${Object.entries(r.results).map(([i,v])=>`<tr><td>${esc(label(i))}</td><td>${v.value}</td><td>${v.pass?'PASS':v.pass===false?'FAIL':'N/A'}</td></tr>`).join('')}</table>`;}
 else body=`<p style="color:var(--fail)">${esc(cl.errors[nid]||'no result')}</p>`;
 const prov=(n.provenance||[]).map(p=>`<tr><td><code>${esc(p.arg)}</code></td><td><span class="badge" style="background:${SRC[p.source]||'#999'}">${esc(p.source)}</span></td><td class="kv">${esc(p.evidence)}</td></tr>`).join('');
 $('ndetail').innerHTML=`<p><code>${n.id}</code> <b>${esc(n.tool)}</b> <span class="badge" style="background:${COLORS[n.stage]}">${n.stage}</span></p><p class="mono">${esc(JSON.stringify(n.args,null,1))}</p>${n.rationale?`<p class="kv">${esc(n.rationale)}</p>`:''}${prov?`<table><tr><th>Arg</th><th>Source</th><th>Evidence</th></tr>${prov}</table>`:''}${body}`;
 paint(r&&r.kind==='checks'?Object.fromEntries(Object.entries(r.results).map(([i,v])=>[i,v.pass])):statusMap(cl),ids);drawViz(r&&(r.viz||r.regions)?r:cl.results[n.inputs[0]]);
}
DATA.clauses.forEach((cl,i)=>{const b=document.createElement('button');b.textContent=cl.id;b.onclick=()=>show(i);$('tabs').append(b)});
show(0);
</script></body></html>
"""
