/** The owner dashboard: one self-contained page (inline CSS and JS, no CDN). Data comes from /api/v1/admin/*. */
import { createHash } from 'node:crypto';

const CSS = `
:root{color-scheme:light;--bg:#f6f6f4;--card:#ffffff;--text:#191919;--muted:#666666;--line:#e3e3df;--grid:#ececea;--accent:#257de0;--warn:#b54708;--ok:#1d7a35}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111111;--card:#191919;--text:#efefef;--muted:#9c9c9c;--line:#2e2e2e;--grid:#262626;--accent:#338ced;--warn:#f0a35e;--ok:#5fcf7a}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1120px;margin:0 auto;padding:16px}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;margin:4px 0 16px}
h1{font-size:20px;margin:0}h2{font-size:16px;margin:28px 0 10px}h3{font-size:14px;margin:0 0 6px;font-weight:600}
.muted{color:var(--muted)}.small{font-size:13px}
button,select,input{font:inherit;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 10px}
button{cursor:pointer}button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
#login{max-width:420px;margin:12vh auto}#login form{display:flex;flex-direction:column;gap:10px}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}
.kpi .v{font-size:28px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1.2}
.kpi .l{color:var(--muted);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.chart{position:relative}.chart .head{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.chart svg{display:block;width:100%;height:120px;touch-action:pan-y}
.chart .g{stroke:var(--grid);stroke-width:1}.chart .ax{font-size:11px;fill:var(--muted)}.chart .ln{fill:none;stroke:var(--accent);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.chart .cr{stroke:var(--muted);stroke-width:1}.chart .dt{fill:var(--accent);stroke:var(--card);stroke-width:2}
.chart .tip{position:absolute;pointer-events:none;background:var(--text);color:var(--bg);font-size:12px;padding:3px 7px;border-radius:6px;white-space:nowrap;transform:translate(-50%,-100%);display:none}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:6px 4px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:13px}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
td{overflow-wrap:anywhere}
.scroll{overflow-x:auto}
#newest{grid-template-columns:1fr}
.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:0 7px;font-size:12px}
.err{color:var(--warn)}
ul.links{margin:0;padding-left:18px}ul.links li{margin:4px 0}
a{color:var(--accent)}
`;

const SCRIPT = `
(function(){
'use strict';
var KEY='avow-admin-token';
var METRICS=[
 ['visitor','Unique visitors'],['pageview','Page views'],['card_registered','Cards registered'],['card_updated','Cards updated'],
 ['intent_registered','Intents registered'],['code_lookup','Verify-code lookups'],['verify_api','Verify API calls'],
 ['report','Reports'],['report_fake_code','Fake-code reports'],['revocation_sync','Revocation syncs'],['log_head','Log heads published']];
var $=function(id){return document.getElementById(id)};
function h(tag,attrs,kids){var e=document.createElement(tag);if(attrs)for(var k in attrs){if(k==='text')e.textContent=attrs[k];else e.setAttribute(k,attrs[k])}
 (kids||[]).forEach(function(c){if(c!=null)e.appendChild(typeof c==='string'?document.createTextNode(c):c)});return e}
function s(tag,attrs){var e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(var k in attrs)e.setAttribute(k,attrs[k]);return e}
function fmt(n){return Number(n||0).toLocaleString()}
function date(t){return t?new Date(t*1000).toISOString().slice(0,16).replace('T',' '):''}
function token(){try{return sessionStorage.getItem(KEY)}catch(e){return null}}
function setToken(t){try{if(t)sessionStorage.setItem(KEY,t);else sessionStorage.removeItem(KEY)}catch(e){}}
var last=null;

function showLogin(msg){$('login').hidden=false;$('app').hidden=true;$('login-msg').textContent=msg||''}
async function load(){
 var t=token();if(!t)return showLogin('');
 $('status').textContent='Loading…';
 var r;try{r=await fetch('/api/v1/admin/stats?days='+$('days').value,{headers:{authorization:'Bearer '+t},cache:'no-store'})}catch(e){$('status').textContent='Network error';return}
 if(r.status===401){setToken(null);return showLogin('That token was not accepted.')}
 if(r.status===429){setToken(null);return showLogin('Too many failed attempts. Wait 15 minutes.')}
 if(!r.ok){$('status').textContent='Error '+r.status;return}
 last=await r.json();$('login').hidden=true;$('app').hidden=false;render(last);
 $('status').textContent='Updated '+new Date().toLocaleTimeString();
}

function kpi(label,value,sub){return h('div',{class:'panel kpi'},[h('div',{class:'v',text:fmt(value)}),h('div',{class:'l',text:label}),sub?h('div',{class:'small muted',text:sub}):null])}

function chart(title,points,parent){
 var total=points.reduce(function(a,p){return a+p.count},0);
 var box=h('div',{class:'panel chart'},[h('div',{class:'head'},[h('h3',{text:title}),h('span',{class:'small muted',text:fmt(total)+' total'})])]);
 var tip=h('div',{class:'tip'});box.appendChild(tip);parent.appendChild(box);
 var W=Math.max(200,box.clientWidth-30),H=120,L=34,R=6,T=8,B=20;
 var max=Math.max(1,Math.max.apply(null,points.map(function(p){return p.count})));
 var step=Math.pow(10,Math.floor(Math.log10(max)));var top=Math.ceil(max/step)*step;if(top<max)top=max;
 var n=points.length,x=function(i){return L+(n<2?0:i*(W-L-R)/(n-1))},y=function(v){return T+(H-T-B)*(1-v/top)};
 var svg=s('svg',{viewBox:'0 0 '+W+' '+H,role:'img','aria-label':title+': '+fmt(total)+' over '+n+' days'});
 (top>=2?[0,top/2,top]:[0,top]).forEach(function(v){svg.appendChild(s('line',{x1:L,x2:W-R,y1:y(v),y2:y(v),class:'g'}));
  var tx=s('text',{x:L-6,y:y(v)+4,'text-anchor':'end',class:'ax'});tx.textContent=fmt(Math.round(v));svg.appendChild(tx)});
 if(n){[0,n-1].forEach(function(i,j){var tx=s('text',{x:x(i),y:H-4,'text-anchor':j?'end':'start',class:'ax'});tx.textContent=points[i].day.slice(5);svg.appendChild(tx)})}
 var d=points.map(function(p,i){return(i?'L':'M')+x(i).toFixed(1)+' '+y(p.count).toFixed(1)}).join(' ');
 svg.appendChild(s('path',{d:d,class:'ln'}));
 var cross=s('line',{y1:T,y2:H-B,class:'cr',visibility:'hidden'});var dot=s('circle',{r:4,class:'dt',visibility:'hidden'});
 svg.appendChild(cross);svg.appendChild(dot);
 function move(ev){if(!n)return;var rc=svg.getBoundingClientRect();var px=(ev.clientX-rc.left)*W/rc.width;
  var i=Math.max(0,Math.min(n-1,Math.round((px-L)/((W-L-R)/Math.max(1,n-1)))));var p=points[i];
  cross.setAttribute('x1',x(i));cross.setAttribute('x2',x(i));cross.setAttribute('visibility','visible');
  dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(p.count));dot.setAttribute('visibility','visible');
  tip.textContent=p.day+': '+fmt(p.count);tip.style.display='block';tip.style.left=(x(i)*rc.width/W+svg.offsetLeft)+'px';tip.style.top=(y(p.count)*rc.height/H+svg.offsetTop-8)+'px'}
 function out(){cross.setAttribute('visibility','hidden');dot.setAttribute('visibility','hidden');tip.style.display='none'}
 svg.addEventListener('pointermove',move);svg.addEventListener('pointerdown',move);svg.addEventListener('pointerleave',out);
 box.appendChild(svg);
}

function table(title,cols,rows,empty){
 var head=h('tr',{},cols.map(function(c){return h('th',{class:c.n?'n':'',text:c.t})}));
 var body=rows.length?rows.map(function(r){return h('tr',{},cols.map(function(c){var v=c.f(r);return h('td',{class:c.n?'n':''},[typeof v==='string'?v:v])}))})
  :[h('tr',{},[h('td',{colspan:cols.length,class:'muted',text:empty||'Nothing yet.'})])];
 return h('div',{class:'panel'},[h('h3',{text:title}),h('div',{class:'scroll'},[h('table',{},[h('thead',{},[head]),h('tbody',{},body)])])]);
}
function top(title,label,rows){return table(title,[{t:label,f:function(r){return r.key}},{t:'Count',n:1,f:function(r){return fmt(r.count)}}],rows)}

function render(d){
 var t=d.totals;var lv=t.cards.by_level;
 var k=$('kpis');k.replaceChildren(
  kpi('Unique visitors',t.visitors,'last '+d.days+' days'),kpi('Page views',t.pageviews,'last '+d.days+' days'),
  kpi('Agent cards',t.cards.total,'L0 '+lv.L0+' · L1 '+lv.L1+' · L2 '+lv.L2+' · L3 '+lv.L3+(t.cards.revoked?' · '+t.cards.revoked+' revoked':'')),
  kpi('Active intents',t.active_intents,'not yet expired'),kpi('Codes looked up',t.codes_looked_up,'last '+d.days+' days'),
  kpi('Reports',t.reports_total,'all time'));
 var c=$('charts');c.replaceChildren();
 METRICS.forEach(function(m){if(d.series[m[0]])chart(m[1],d.series[m[0]],c)});
 Object.keys(d.series).forEach(function(m){if(!METRICS.some(function(x){return x[0]===m})&&['referrer','lang','country'].indexOf(m)<0)chart(m,d.series[m],c)});
 $('tops').replaceChildren(top('Top pages','Path',d.top.pages),top('Top referrers','Host',d.top.referrers),
  top('Languages','Language',d.top.languages),top('Countries','Country',d.top.countries),top('Operator domains','Domain',d.top.operator_domains));
 var bd=d.breakdown;$('usage').replaceChildren(
  top('Cards registered by level','Level',bd.card_registered||[]),top('Intents by purpose','Purpose',bd.intent_registered||[]),
  top('Code lookups by result','Result',bd.code_lookup||[]),top('Verify API by type','Type',bd.verify_api||[]),top('Reports by reason','Reason',bd.report||[]));
 $('newest').replaceChildren(
  table('Newest agent cards',[{t:'Name',f:function(r){return r.name||'(no name)'}},{t:'Avow ID',f:function(r){return r.id}},{t:'Operator',f:function(r){return r.operator}},
   {t:'Level',f:function(r){return h('span',{class:'badge',text:r.level+(r.revoked?' revoked':'')})}},{t:'Created (UTC)',f:function(r){return date(r.created)}}],d.newest_cards),
  table('Newest reports',[{t:'Reason',f:function(r){return r.reason}},{t:'Target',f:function(r){return r.target}},{t:'Created (UTC)',f:function(r){return date(r.created)}}],d.newest_reports));
}

async function external(){
 var npm=$('npm'),gh=$('gh');
 try{var r=await fetch('https://api.npmjs.org/downloads/point/last-week/@avowprotocol/sdk');
  if(r.ok){var j=await r.json();npm.textContent=fmt(j.downloads)+' downloads last week'}else npm.textContent=r.status===404?'not public yet':'unavailable ('+r.status+')'}catch(e){npm.textContent='unavailable'}
 try{var g=await fetch('https://api.github.com/repos/avowprotocol/avow');
  if(g.ok){var k=await g.json();gh.textContent=fmt(k.stargazers_count)+' stars · '+fmt(k.forks_count)+' forks · '+fmt(k.open_issues_count)+' open issues'}else gh.textContent=g.status===404?'not public yet':'unavailable ('+g.status+')'}catch(e){gh.textContent='unavailable'}
}

$('login-form').addEventListener('submit',function(ev){ev.preventDefault();var v=$('token').value.trim();if(!v)return;setToken(v);$('token').value='';load()});
$('days').addEventListener('change',load);$('refresh').addEventListener('click',load);
$('logout').addEventListener('click',function(){setToken(null);last=null;showLogin('Signed out.')});
var rt;window.addEventListener('resize',function(){clearTimeout(rt);rt=setTimeout(function(){if(last)render(last)},150)});
external();load();
})();
`;

/** Hash for the Content-Security-Policy, so the page runs its own inline script and nothing else. */
export const ADMIN_SCRIPT_HASH = `sha256-${createHash('sha256').update(SCRIPT).digest('base64')}`;
export const ADMIN_STYLE_HASH = `sha256-${createHash('sha256').update(CSS).digest('base64')}`;

export const ADMIN_CSP = [
  "default-src 'none'", `script-src '${ADMIN_SCRIPT_HASH}'`, `style-src '${ADMIN_STYLE_HASH}'`,
  "connect-src 'self' https://api.npmjs.org https://api.github.com", "img-src 'self' data:", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ');

export const ADMIN_PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><meta name="referrer" content="no-referrer">
<title>Avow owner dashboard</title><style>${CSS}</style></head>
<body><main>
<section id="login" class="panel" hidden>
  <h1>Avow owner dashboard</h1>
  <p class="muted small">Paste the admin token. It stays in this browser tab only (sessionStorage) and is sent as a Bearer header.</p>
  <form id="login-form"><input id="token" type="password" autocomplete="off" placeholder="Admin token" aria-label="Admin token" required>
  <button class="primary" type="submit">Open dashboard</button><span id="login-msg" class="err small" role="alert"></span></form>
</section>
<div id="app" hidden>
<header><h1>Avow owner dashboard</h1>
  <div class="controls"><label class="small muted" for="days">Range</label>
  <select id="days"><option value="7">7 days</option><option value="30" selected>30 days</option><option value="90">90 days</option><option value="365">365 days</option></select>
  <button id="refresh" type="button">Refresh</button><button id="logout" type="button">Sign out</button></div></header>
<p id="status" class="small muted" aria-live="polite"></p>
<div id="kpis" class="kpis"></div>
<h2>Per day</h2><div id="charts" class="grid"></div>
<h2>Website</h2><div id="tops" class="grid"></div>
<h2>Protocol usage</h2><div id="usage" class="grid"></div>
<h2>Newest</h2><div id="newest" class="grid"></div>
<h2>External</h2>
<div class="grid"><div class="panel"><h3>npm: @avowprotocol/sdk</h3><p id="npm" class="muted">Loading…</p>
  <ul class="links"><li><a href="https://www.npmjs.com/package/@avowprotocol/sdk" rel="noopener noreferrer" target="_blank">Package page</a></li></ul></div>
 <div class="panel"><h3>GitHub: avowprotocol/avow</h3><p id="gh" class="muted">Loading…</p>
  <ul class="links"><li><a href="https://github.com/avowprotocol/avow/pulse" rel="noopener noreferrer" target="_blank">Pulse</a></li>
  <li><a href="https://github.com/avowprotocol/avow/graphs/traffic" rel="noopener noreferrer" target="_blank">Traffic</a></li></ul></div>
 <div class="panel"><h3>Search engines</h3><ul class="links">
  <li><a href="https://search.google.com/search-console" rel="noopener noreferrer" target="_blank">Google Search Console</a></li>
  <li><a href="https://www.bing.com/webmasters" rel="noopener noreferrer" target="_blank">Bing Webmaster Tools</a></li></ul></div></div>
<p class="small muted">Counts are daily aggregates. No cookies, no raw IPs, no phone numbers. Visitors who send Do Not Track or Global Privacy Control are not counted.</p>
</div>
</main><script>${SCRIPT}</script></body></html>`;
