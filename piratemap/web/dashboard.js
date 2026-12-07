'use strict';
const $ = id => document.getElementById(id);
let focusDetail = false;
let key = '', abort, generation = 0, before = '', next = '', selected = '', refreshing = false, pending = false;
const number = n => Number(n || 0).toLocaleString();
const money = n => '$' + Number(n || 0).toFixed(6);
const date = n => new Date(n * 1000).toISOString().replace('T', ' ').slice(0, 19);
function node(tag, text, cls) { const el = document.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; }
function cell(row, text) { row.append(node('td', text)); }
function params() {
  const p = new URLSearchParams();
  for (const id of ['route','backend','category','status','kind']) if ($(id).value) p.set(id,$(id).value);
  const range = $('range').value;
  if (range === 'custom') {
    for (const id of ['start','end']) {
      const value = Date.parse($(id).value + 'Z') / 1000;
      if (!Number.isFinite(value)) throw Error('Choose both custom UTC dates.');
      p.set(id,value);
    }
  } else if (range !== 'today') p.set('start',Date.now()/1000 - Number(range));
  return p;
}
async function api(path, options={}) {
  const r = await fetch(path,{...options,headers:{Authorization:'Bearer '+key,'Content-Type':'application/json',...(options.headers||{})},signal:abort.signal});
  if (r.status === 401) { signout(); throw Error('Dashboard key was rejected.'); }
  if (!r.ok) {const data=await r.json().catch(()=>({}));throw Error((data.error||data.detail||'Request failed ('+r.status+')')+(data.fields?.length?' � '+data.fields.map(f=>f.path+': '+f.message).join('; '):''));}
  return r.json();
}
function chart(id, rows, field, dollars=false) {
  const target=$(id); target.replaceChildren();
  if (!rows.length) {target.append(node('p','No activity in this range.'));return;}
  const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 400 120');svg.setAttribute('class','chart');svg.setAttribute('role','img');
  svg.setAttribute('aria-label',field+' over time');
  const max=Math.max(...rows.map(r=>r[field]),1e-9), width=400/rows.length;
  rows.forEach((r,i)=>{const bar=document.createElementNS(ns,'rect');bar.setAttribute('x',i*width+1);bar.setAttribute('y',105-r[field]/max*100);bar.setAttribute('width',Math.max(1,width-2));bar.setAttribute('height',Math.max(1,r[field]/max*100));const title=document.createElementNS(ns,'title');title.textContent=date(r.ts)+' UTC: '+(dollars?money(r[field]):number(r[field]));bar.append(title);svg.append(bar);});
  target.append(node('p','Peak: '+(dollars?money(max):number(max)),'muted'),svg,node('p',date(rows[0].ts)+' — '+date(rows.at(-1).ts)+' UTC','muted'));
}
function renderSummary(s) {
  $('cards').replaceChildren();
  const count=Object.values(s.counts).reduce((a,b)=>a+b,0);
  for(const [label,value] of [['Requests',number(count)],['Active / failed',number(s.counts.running)+' / '+number((s.counts.failed||0)+(s.counts.interrupted||0))],['Input / output tokens',number(s.totals.input_tokens)+' / '+number(s.totals.output_tokens)],['Total tokens',number(s.totals.total_tokens)],['Accounting USD',money(s.totals.accounting_usd+s.legacy.accounting_usd)]]) {
    const card=node('div',undefined,'card');card.append(node('span',label),node('strong',value));$('cards').append(card);
  }
  $('budget').textContent='Global budget usage (UTC): today '+money(s.budgets.today.usd)+' / '+money(s.budgets.limits.daily_usd)+' · month '+money(s.budgets.month.usd)+' / '+money(s.budgets.limits.monthly_usd);
  $('sources').textContent='Tokens: '+s.token_sources.map(x=>(x.token_source||'unknown')+' '+number(x.total_tokens)).join(' · ')+' | Costs: '+s.cost_sources.map(x=>x.cost_source+' '+money(x.accounting_usd)).join(' · ')+(s.legacy.calls?' | Legacy accounting: '+s.legacy.calls+' calls, '+money(s.legacy.accounting_usd)+' (token details unavailable)':'');
  for (const [id,values] of [['route',s.options.routes],['backend',s.options.backends],['category',s.options.categories]]) if ($(id).options.length===1) for(const value of values) {const opt=node('option',value);opt.value=value;$(id).append(opt);}
  function buckets(rows) {
    const found=new Map(rows.map(r=>[r.ts,r])), result=[];
    for(let ts=Math.floor(s.start/s.bucket_seconds)*s.bucket_seconds;ts<s.end;ts+=s.bucket_seconds)
      result.push(found.get(ts)||{ts,requests:0,total_tokens:0,accounting_usd:0});
    return result;
  }
  chart('request-chart',buckets(s.request_series),'requests');chart('token-chart',buckets(s.series),'total_tokens');chart('cost-chart',buckets(s.series),'accounting_usd',true);
  $('backends').replaceChildren();for(const x of s.backends){const tr=node('tr');for(const value of [x.backend,number(x.calls),number(x.total_tokens),money(x.accounting_usd)])cell(tr,value);$('backends').append(tr);}
  $('routes').replaceChildren();for(const x of s.routes){const tr=node('tr');for(const value of [x.route,x.backend,x.model,number(x.calls),number(x.total_tokens),money(x.accounting_usd)]) cell(tr,value);$('routes').append(tr);}
  $('updated').textContent='Updated '+date(s.generated_at)+' UTC';
}
function renderRequests(data) {
  next=data.next_cursor;$('older').disabled=!next;$('newest').disabled=!before;$('requests').replaceChildren();
  if(!data.requests.length){const tr=node('tr');const td=node('td','No requests match these filters.');td.colSpan=8;tr.append(td);$('requests').append(tr);}
  for(const r of data.requests){const tr=node('tr');const solver=r.calls.filter(c=>c.category!=='classifier').at(-1);const estimated=r.calls.some(c=>c.token_source!=='reported');
    for(const value of [date(r.ts),r.status,[r.alias||'—',r.category||'—',r.route||'—'].join(' → '),solver?solver.model+' / '+(solver.effort||'default'):'—',number(r.duration_ms)+' ms',(estimated?'~':'')+number(r.total_tokens),money(r.accounting_usd)]) cell(tr,value);
    const td=node('td'),b=node('button','Details');b.addEventListener('click',()=>{selected=r.id;focusDetail=true;refresh();});td.append(b);tr.append(td);$('requests').append(tr);
  }
}
function renderDetail(r) {
  $('detail').hidden=false;const target=$('detail-content');target.replaceChildren(node('p',r.id+' · '+r.kind+' · '+r.status+' · '+(r.reason||'')));
  const list=node('ol',undefined,'timeline');for(const e of r.events){let detail=e.detail;if(e.context){const c=e.context;detail=c.decision+' | estimated input '+number(c.estimated_input_tokens)+' + buffer '+number(c.buffer_tokens)+' + output '+number(c.reserved_output_tokens||c.output_allowance)+(c.output_cap_enforced===false?' (uncapped upstream)':'')+' | window '+(c.context_window_tokens?number(c.context_window_tokens):'unknown')+' | input cap '+(c.max_input_tokens?number(c.max_input_tokens):'none')+' | '+c.estimation_method+' | '+c.source+(c.stale?' (stale)':'');}list.append(node('li',date(e.ts)+' · '+e.kind+(e.route?' · '+e.route:'')+(detail?' · '+detail:'')));}target.append(list);
  for(const c of r.calls){target.append(node('h3',c.category+' · '+c.route+' · '+c.model+' · '+(c.effort||'default effort')),node('p',c.status+' | input '+number(c.input_tokens)+(c.reported_input===null?' (estimated)':'')+' · output '+number(c.output_tokens)+(c.reported_output===null?' (estimated)':'')+' · total '+number(c.total_tokens)+' ('+c.token_source+') | '+money(c.accounting_usd)+' ('+c.cost_source+') | budget tokens '+number(c.budget_tokens)));}
}
async function refresh() {
  if(!key)return;if(refreshing){pending=true;return;}refreshing=true;const g=generation;
  try {const p=params(), history=new URLSearchParams(p);if(before)history.set('before',before);const [s,r,d]=await Promise.all([api('/api/summary?'+p),api('/api/requests?'+history),selected?api('/api/requests/'+encodeURIComponent(selected)):null]);if(g!==generation)return;renderSummary(s);renderRequests(r);if(d){renderDetail(d);if(focusDetail){$('detail').scrollIntoView({block:'start'});focusDetail=false;}}$('error').textContent='';}
  catch(e){if(e.name!=='AbortError')$('error').textContent=e.message;}
  finally{refreshing=false;if(pending){pending=false;refresh();}}
}
async function connect(g) {
  let retry=1000;
  while(key && g===generation){try{
    $('connection').textContent='Connecting…';
    const r=await fetch('/api/events',{headers:{Authorization:'Bearer '+key},signal:abort.signal});
    if(r.status===401){signout();$('error').textContent='Dashboard key was rejected.';return;}
    if(!r.ok)throw Error('Stream unavailable');
    $('login').hidden=true;$('dashboard').hidden=false;$('logout').hidden=false;$('connection').textContent='Live';retry=1000;
    const reader=r.body.getReader(),decoder=new TextDecoder();let buffer='';
    while(true){let timer;const {done,value}=await Promise.race([reader.read(),new Promise((_,reject)=>{timer=setTimeout(()=>{reader.cancel();reject(Error('Heartbeat timeout'));},35000);})]).finally(()=>clearTimeout(timer));if(done)break;buffer+=decoder.decode(value,{stream:true});let cut;while((cut=buffer.indexOf('\n\n'))!==-1){buffer=buffer.slice(cut+2);refresh();}}
  }catch(e){if(e.name==='AbortError')return;}
  if(!key||g!==generation)return;$('connection').textContent='Disconnected · reconnecting…';await new Promise(resolve=>setTimeout(resolve,retry));retry=Math.min(retry*2,10000);
  }
}
function signout(){window.dispatchEvent(new CustomEvent('piratemap-session',{detail:null}));generation++;key='';if(abort)abort.abort();$('key').value='';$('login').hidden=false;$('dashboard').hidden=true;$('logout').hidden=true;$('connection').textContent='Signed out';selected='';before='';}
$('login').addEventListener('submit',e=>{e.preventDefault();key=$('key').value;$('key').value='';abort=new AbortController();generation++;api('/api/features').then(features=>window.dispatchEvent(new CustomEvent('piratemap-session',{detail:{api,features,session:generation}}))).catch(e=>{$('error').textContent=e.message;});connect(generation);});
$('logout').addEventListener('click',signout);
for(const id of ['range','start','end','route','backend','category','status','kind'])$(id).addEventListener('change',()=>{generation++;before='';$('start-label').hidden=$('end-label').hidden=$('start').disabled=$('end').disabled=$('range').value!=='custom';if(key){abort.abort();abort=new AbortController();connect(generation);}refresh();});
$('older').addEventListener('click',()=>{before=next;refresh();});$('newest').addEventListener('click',()=>{before='';refresh();});$('close-detail').addEventListener('click',()=>{selected='';$('detail').hidden=true;});
const now=new Date();$('end').value=now.toISOString().slice(0,16);$('start').value=new Date(now-86400000).toISOString().slice(0,16);
