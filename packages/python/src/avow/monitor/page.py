"""The dashboard and sign-in pages (one file each, no external assets). Everything from the
server is written with textContent, never as HTML."""

_STYLE = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#14202b;--muted:#5b6670;--line:#e3e1da;--accent:#0f766e;--ok:#15803d;--okbg:#e8f5ec;--bad:#b42318;--badbg:#fdecea;--warn:#a15c07;--warnbg:#fdf3e3;--grey:#475467;--greybg:#eef0f2}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;align-items:center;gap:12px;padding:14px 24px;background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:2}
header h1{font-size:18px;margin:0}header .sp{flex:1}header small{color:var(--muted)}
main{max-width:1200px;margin:0 auto;padding:20px 24px 60px}
h2{font-size:16px;margin:28px 0 10px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tile b{display:block;font-size:28px;font-variant-numeric:tabular-nums}.tile span{color:var(--muted);font-size:13px}
.tile.bad b{color:var(--bad)}.tile.ok b{color:var(--ok)}.tile.warn b{color:var(--warn)}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:auto}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);font-weight:600;background:#fbfaf7}
tr:last-child td{border-bottom:0}td small{display:block;color:var(--muted);font-size:12px;word-break:break-all}
.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.b{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.b.ok{background:var(--okbg);color:var(--ok)}.b.bad{background:var(--badbg);color:var(--bad)}.b.warn{background:var(--warnbg);color:var(--warn)}.b.grey{background:var(--greybg);color:var(--grey)}
button,select{font:inherit;border-radius:8px;border:1px solid var(--line);background:var(--card);padding:6px 12px;cursor:pointer;color:var(--ink)}
button.stop{border-color:var(--bad);color:var(--bad);font-weight:600}button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #99d5cf;outline-offset:1px}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.empty{padding:18px;color:var(--muted)}.note{color:var(--muted);font-size:13px;margin:6px 0 0}.err{color:var(--bad)}
"""

LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Avow Monitor: sign in</title><style>""" + _STYLE + """
form{max-width:360px;margin:12vh auto;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;display:grid;gap:12px}
input{font:inherit;padding:10px 12px;border:1px solid var(--line);border-radius:8px}
</style></head><body><form id="f"><h1 style="margin:0;font-size:20px">Avow Monitor</h1>
<label for="t">Admin token</label><input id="t" type="password" autocomplete="current-password" required>
<button class="primary" type="submit">Sign in</button><p id="m" class="err" role="status"></p></form>
<script>
document.getElementById('f').addEventListener('submit',function(e){e.preventDefault();var m=document.getElementById('m');m.textContent='';
fetch('/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({token:document.getElementById('t').value})})
.then(function(r){if(r.ok)location.reload();else m.textContent=r.status===429?'Too many attempts. Try again in 15 minutes.':'Wrong token.';})
.catch(function(){m.textContent='Could not reach the monitor.';});});
</script></body></html>"""

DASHBOARD_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Avow Monitor</title><style>""" + _STYLE + """</style></head><body>
<header><h1>Avow Monitor</h1><small id="upd"></small><span class="sp"></span><button id="out" type="button">Sign out</button></header>
<main>
<section aria-labelledby="h-today"><h2 id="h-today">Today</h2><div class="tiles" id="tiles"></div><p class="note" id="mail"></p></section>
<section aria-labelledby="h-agents"><h2 id="h-agents">Agents</h2><div class="box"><table><thead><tr>
<th>Agent</th><th>Status</th><th>Last seen</th><th class="num">Allowed</th><th class="num">Blocked</th><th class="num">Failed</th><th>Records</th><th></th></tr></thead>
<tbody id="agents"></tbody></table></div></section>
<section aria-labelledby="h-alerts"><h2 id="h-alerts">Alerts</h2><div class="box"><table><thead><tr><th>When</th><th>What</th><th>Agent</th><th>Action</th><th>Why</th></tr></thead>
<tbody id="alerts"></tbody></table></div></section>
<section aria-labelledby="h-act"><h2 id="h-act">Activity</h2>
<div class="row"><label for="fa">Agent</label><select id="fa"><option value="">All agents</option></select>
<label for="fo">Result</label><select id="fo"><option value="">All</option><option value="done">Allowed</option><option value="denied">Blocked</option><option value="failed">Failed</option></select><button id="csv" type="button">Download CSV</button></div>
<div class="box"><table><thead><tr><th>When</th><th>Agent</th><th>Action</th><th>Result</th><th>Details</th></tr></thead><tbody id="act"></tbody></table></div>
<div class="row" style="margin-top:10px"><button id="more" type="button">Show older</button></div></section>
</main>
<script>
(function(){
var H={'content-type':'application/json','X-Avow':'1'};
function el(t,cls,txt){var e=document.createElement(t);if(cls)e.className=cls;if(txt!=null)e.textContent=String(txt);return e;}
function td(txt,cls){return el('td',cls,txt);}
function badge(txt,kind){return el('span','b '+kind,txt);}
function when(t){var d=new Date(t*1000),n=new Date();return d.toDateString()===n.toDateString()?d.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}):d.toLocaleString([], {day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});}
function ago(t,now){var s=Math.max(0,now-t);if(s<60)return s+' s ago';if(s<3600)return Math.floor(s/60)+' min ago';if(s<86400)return Math.floor(s/3600)+' h ago';return Math.floor(s/86400)+' days ago';}
function api(path,opt){return fetch(path,opt).then(function(r){if(r.status===401){location.reload();throw new Error('signed out');}return r.json();});}
var RESULT={done:['Allowed','ok'],denied:['Blocked','bad'],failed:['Failed','warn'],cancelled:['Cancelled','grey'],duplicate:['Duplicate','grey']};
var ALERT={blocked:['Blocked','bad'],rejected:['Not approved','bad'],bypassed:['Went around guard','bad'],failed:['Failed','warn'],stopped:['Stopped','grey'],
 limit_near:['Limit nearly used','warn'],chain_broken:['Records tampered','bad'],needs_approval:['Waiting for approval','warn'],approved:['Approved','ok'],
 stop_requested:['Stop pressed','grey'],resume_requested:['Resume pressed','grey']};
var agentsSeen={};
function status(a,now){
 if(a.stop_reason&&a.guard_stopped)return['Stopped','grey'];
 if(a.stop_reason)return['Stopping\\u2026','warn'];
 if(a.guard_stopped)return['Stopped on device','grey'];
 if(now-a.last_seen>120)return['Offline','warn'];
 return['Active','ok'];}
function tiles(t){var box=document.getElementById('tiles');box.textContent='';
 [['Actions',t.actions,''],['Allowed',t.done,'ok'],['Blocked',t.denied,t.denied?'bad':''],['Failed',t.failed,t.failed?'warn':''],['Alerts',t.alerts,t.alerts?'warn':'']].forEach(function(x){
 var d=el('div','tile '+x[2]);d.appendChild(el('b',null,x[1]));d.appendChild(el('span',null,x[0]));box.appendChild(d);});}
function act(path,agent,extra){return api(path,{method:'POST',headers:H,body:JSON.stringify(Object.assign({agent:agent},extra||{}))});}
function agents(list,now){var tb=document.getElementById('agents');tb.textContent='';
 if(!list.length){var r=el('tr');var c=td('No agents yet. Connect a guard with MonitorLink (see the README).','empty');c.colSpan=8;r.appendChild(c);tb.appendChild(r);}
 var fa=document.getElementById('fa');
 list.forEach(function(a){var r=el('tr');var n=td(a.name||'(no name)');n.appendChild(el('small',null,a.id));r.appendChild(n);
  var s=status(a,now);var sc=el('td');sc.appendChild(badge(s[0],s[1]));if(a.stop_reason)sc.appendChild(el('small',null,a.stop_reason));r.appendChild(sc);
  r.appendChild(td(ago(a.last_seen,now)));r.appendChild(td(a.done,'num'));r.appendChild(td(a.denied,'num'));r.appendChild(td(a.failed,'num'));
  var ch=el('td');ch.appendChild(a.chain_ok?badge('OK','ok'):badge('Problem','bad'));if(!a.chain_ok&&a.chain_problem)ch.appendChild(el('small',null,a.chain_problem));
  ch.appendChild(el('small',null,a.head_seq+' records'));r.appendChild(ch);
  var b=el('td');var btn;
  if(a.stop_reason){btn=el('button',null,'Resume');btn.type='button';btn.onclick=function(){if(confirm('Let '+(a.name||a.id)+' act again?'))act('/api/v1/agents/resume',a.id).then(load);};}
  else{btn=el('button','stop','Stop');btn.type='button';btn.onclick=function(){var why=prompt('Stop '+(a.name||a.id)+'? It stops at its next check-in (a few seconds).\\nReason (optional):','');if(why!==null)act('/api/v1/agents/stop',a.id,{reason:why}).then(load);};}
  b.appendChild(btn);var rc=el('button',null,'Check records');rc.type='button';rc.style.marginLeft='6px';
  rc.onclick=function(){rc.disabled=true;act('/api/v1/agents/recheck',a.id).then(function(x){rc.disabled=false;alert(x.ok?('All '+x.receipts+' records are signed and unbroken.'):('Problem: '+(x.reason||x.code)));});};
  b.appendChild(rc);r.appendChild(b);tb.appendChild(r);
  if(!agentsSeen[a.id]){agentsSeen[a.id]=1;var o=el('option',null,a.name||a.id);o.value=a.id;fa.appendChild(o);}});}
function alerts(list){var tb=document.getElementById('alerts');tb.textContent='';
 if(!list.length){var r=el('tr');var c=td('No alerts.','empty');c.colSpan=5;r.appendChild(c);tb.appendChild(r);return;}
 list.forEach(function(e){var r=el('tr');r.appendChild(td(when(e.at),'num'));var k=ALERT[e.type]||[e.type,'grey'];var c=el('td');c.appendChild(badge(k[0],k[1]));r.appendChild(c);
  r.appendChild(td(e.agent_name||e.agent||''));var a=td(e.action||'');if(e.target)a.appendChild(el('small',null,e.target));r.appendChild(a);r.appendChild(td(e.reason||e.code||''));tb.appendChild(r);});}
var oldest=null;
function rows(list,append){var tb=document.getElementById('act');if(!append)tb.textContent='';
 if(!list.length&&!append){var r=el('tr');var c=td('No activity yet.','empty');c.colSpan=5;r.appendChild(c);tb.appendChild(r);}
 list.forEach(function(x){var r=el('tr');r.appendChild(td(when(x.at),'num'));r.appendChild(td(x.agent_name||x.agent));var a=td(x.action);if(x.target)a.appendChild(el('small',null,x.target));r.appendChild(a);
  var k=RESULT[x.outcome]||[x.outcome,'grey'];var c=el('td');c.appendChild(badge(k[0],k[1]));if(x.confirmed)c.appendChild(el('small',null,'approved by a person'));r.appendChild(c);
  r.appendChild(td([x.code,x.reason].filter(Boolean).join(': ')));tb.appendChild(r);oldest=x.at;});
 document.getElementById('more').hidden=list.length<100;}
function activityQuery(){return '?agent='+encodeURIComponent(document.getElementById('fa').value)+'&outcome='+encodeURIComponent(document.getElementById('fo').value);}
function activity(append){var q=activityQuery()+(append&&oldest?'&before='+oldest:'');
 return api('/api/v1/receipts'+q).then(function(d){rows(d.receipts,append);});}
function load(){return api('/api/v1/overview').then(function(d){tiles(d.today);agents(d.agents,d.now);alerts(d.alerts);
 var m=document.getElementById('mail');m.className='note'+(d.email&&d.email.last_error?' err':'');
 m.textContent=d.email?(d.email.last_error?'Email alerts are failing: '+d.email.last_error:'Email alerts go to '+d.email.to.join(', ')+'.'):'Email alerts are off (set the SMTP settings to turn them on).';
 document.getElementById('upd').textContent='Updated '+new Date().toLocaleTimeString();}).then(function(){if(!oldest||document.getElementById('act').children.length<=100)return activity(false);});}
document.getElementById('fa').onchange=document.getElementById('fo').onchange=function(){oldest=null;activity(false);};
document.getElementById('csv').onclick=function(){location.href='/api/v1/receipts.csv'+activityQuery();};
document.getElementById('more').onclick=function(){activity(true);};
document.getElementById('out').onclick=function(){fetch('/logout',{method:'POST'}).then(function(){location.reload();});};
load();setInterval(function(){if(!document.hidden)load();},10000);
})();
</script></body></html>"""
