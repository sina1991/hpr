"use strict";
const $=id=>document.getElementById(id);
const form=$("config"), base="historical/optimization";
const lists=["range_bars","max_range_pips","breakout_pips","body_ratio","rr"];
const scalars=["min_range_pips","sl_buffer_ticks","capital","quantity","pip_size","tick_size","spread","slippage","commission","contract_size","lot_step","min_lot","max_lot"];
let datasetInfo=null;
const stage=document.body.dataset.stage;
const stageQuery=new URLSearchParams(location.search);
const stageLink=(target, id=job.id, extra={})=>(
  (target==="optimization" ? base : "historical/workflow/"+target)+"?"+new URLSearchParams({...extra,job:id||""})
);
let job={status:"idle",id:stageQuery.get("job")||undefined}, offset=0, initialized=false, busy=false;
const fmt=n=>n==null?"—":Number(n).toFixed(2);
const stamp=n=>n===null?"—":new Date(n*1000).toISOString();
function dates(n){return stamp(n).slice(0,10);}
async function api(path,options){
  const res=await fetch(base+path,options);
  if(!res.ok){const e=await res.json().catch(()=>({detail:res.statusText}));throw Error(typeof e.detail==="string"?e.detail:JSON.stringify(e.detail));}
  return res.json();
}
function load(c, useDefaults=false){
  for(const k of lists)form.elements[k].value=c[k].map(x=>k==="body_ratio"?Math.round(x*10000)/100:x).join(", ");
  for(const k of scalars)form.elements[k].value=c[k]??({contract_size:100,lot_step:.01,min_lot:.01,max_lot:100}[k]);
  for(const cb of form.querySelectorAll('[name=sizing_modes]'))cb.checked=(c.sizing_modes||["fixed_volume"]).includes(cb.value);
  form.elements.risk_percent.value=(c.risk_percent||[1]).join(", ");
  for(const k of ["start","end"])form.elements[k].value=dates(c[k]);
  $("oosEnabled").checked=c.validation_start!=null || useDefaults || !job.id;
  form.elements.validation_top.value=c.validation_top||10;
  form.elements.validation_min_trades.value=c.validation_min_trades||20;
  if(c.validation_start!=null)form.elements.validation_start.value=dates(c.validation_start);
  else defaultSplit();
  count();
}
function config(){
  const c={};
  for(const k of lists){
    const tokens=form.elements[k].value.split(",").map(x=>x.trim());
    if(tokens.some(x=>x===""||!Number.isFinite(Number(x))))throw Error("Invalid grid: "+k);
    c[k]=tokens.map(x=>Number(x)/(k==="body_ratio"?100:1));
  }
  for(const k of scalars)c[k]=Number(form.elements[k].value);
  c.sizing_modes=Array.from(form.querySelectorAll('[name=sizing_modes]:checked'),x=>x.value);
  c.risk_percent=form.elements.risk_percent.value.split(",").map(x=>Number(x.trim()));
  if(!c.sizing_modes.length||c.risk_percent.some(x=>!Number.isFinite(x)||x<=0||x>100))throw Error("Select sizing modes and valid risk percentages");
  for(const k of ["start","end"])c[k]=Date.parse(form.elements[k].value+"T00:00:00Z")/1000+(k==="end"?86340:0);
  c.validation_start=$("oosEnabled").checked?Date.parse(form.elements.validation_start.value+"T00:00:00Z")/1000:null;
  c.validation_top=Number(form.elements.validation_top.value);
  c.validation_min_trades=Number(form.elements.validation_min_trades.value);
  if($("oosEnabled").checked&&!Number.isFinite(c.validation_start))throw Error("Select validation start");
  return c;
}
function defaultSplit(){
  const end=new Date(form.elements.end.value+"T00:00:00Z");
  if(!Number.isFinite(end.getTime()))return;
  end.setUTCDate(end.getUTCDate()+1);
  const day=end.getUTCDate();end.setUTCDate(1);end.setUTCMonth(end.getUTCMonth()-1);
  const max=new Date(Date.UTC(end.getUTCFullYear(),end.getUTCMonth()+1,0)).getUTCDate();
  end.setUTCDate(Math.min(day,max));
  form.elements.validation_start.value=end.toISOString().slice(0,10);
}
$("reserveFinal").onclick=()=>{
  if(datasetInfo?.last==null){$("reserveHint").textContent="ابتدا داده تاریخی را دریافت کنید.";return;}
  const exclusive=new Date((datasetInfo.last+86400)*1000);exclusive.setUTCHours(0,0,0,0);
  const shift=(months)=>{const d=new Date(exclusive);const day=d.getUTCDate();d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()-months);d.setUTCDate(Math.min(day,new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate()));return d;};
  const start=shift(4),selectionEnd=shift(1),validation=shift(2),previous=new Date(selectionEnd);previous.setUTCDate(previous.getUTCDate()-1);
  if(datasetInfo.first>start.getTime()/1000+3*86400){$("reserveHint").textContent="پوشش چهار ماه کافی نیست؛ داده ۴ ماهه را دانلود کنید.";return;}
  form.elements.start.value=start.toISOString().slice(0,10);form.elements.end.value=previous.toISOString().slice(0,10);
  form.elements.validation_start.value=validation.toISOString().slice(0,10);$("oosEnabled").checked=true;
  $("reserveHint").textContent="ماه نهایی محفوظ: "+selectionEnd.toISOString().slice(0,10)+" تا "+dates(datasetInfo.last);count();
};
$("splitDefault").onclick=()=>{defaultSplit();count();};
form.elements.end.addEventListener("change",()=>{defaultSplit();count();});
function count(){try{$("total").textContent=(()=>{const c=config();return lists.reduce((n,k)=>n*c[k].length,1)*c.sizing_modes.reduce((n,m)=>n+(m==="fixed_volume"?1:c.risk_percent.length),0);})().toLocaleString()+" ترکیب";}catch(e){$("total").textContent=e.message;}}
form.addEventListener("input",count);
function active(){return ["running","pausing","stopping"].includes(job.status);}
function render(){
  const ready=job.status==="finished" && job.config?.validation_start!=null;
  $("optHandoff").hidden=!ready;
  $("optNext").href=stageLink("advanced");
  $("optReport").hidden=!job.done||active();
  $("optReport").href=stageLink("reports");
  $("stageBack").hidden=stage==="optimization";
  $("stageBack").href=stageLink({advanced:"optimization",final:"advanced",reports:"final"}[stage]);

  $("progress").max=(job.total||1)+(job.validation_total||0);$("progress").value=(job.done||0)+(job.validation_done||0);
  $("status").textContent=job.status+(job.id?" · "+job.done+" / "+job.total:"")+(job.error?" · "+job.error:"");
  $("resetDefaults").disabled=busy;
  $("startRun").disabled=busy||active();$("pause").disabled=busy||job.status!=="running";
  $("resume").disabled=busy||job.status!=="paused";$("stop").disabled=busy||!["running","pausing","paused"].includes(job.status);
  if(job.validation_total!=null)$("status").textContent+=" · OOS "+job.validation_done+" / "+job.validation_total;
  $("loadReport").disabled=busy||active()||!job.done;
  $("export").disabled=!job.done;$("refresh").disabled=!job.id;
  $("prev").disabled=offset===0;$("next").disabled=offset+100>=(job.done||0);
  if(job.data){const d=job.data;$("coverage").textContent="Snapshot: "+ d.count+" M1 · "+stamp(d.first)+" → "+stamp(d.last)+" · Gaps: "+d.gaps+" · Absent minutes: "+d.absent_minutes+" · SHA256: "+d.sha256;}
}
async function poll(){
  const previous=job.done;
  const r=await api("/status"+(job.id?"?job="+job.id:""));
  job=r.job;datasetInfo=r.dataset;
  $("dataset").textContent=r.dataset.symbol+" · "+r.dataset.source+" · M1 · "+r.dataset.count+" candles · "+stamp(r.dataset.first)+" → "+stamp(r.dataset.last);
  if(!initialized){load(job.config||r.defaults);initialized=true;}
  render();
  if(stage==="optimization"&&previous!==job.done&&job.done)await table();
}
function record(r){const p=r.parameters,m=r.metrics;return [r.id,p.range_bars,p.max_range_pips,p.breakout_pips,p.body_ratio*100,p.rr,p.sizing_mode||"fixed_volume",p.risk_percent??"",m.sizing_rejections??0,m.trades,fmt(m.win_rate),fmt(m.net_profit),fmt(m.profit_factor),fmt(m.max_drawdown),fmt(m.max_drawdown_pct),m.ambiguous_exits];}
async function table(){
  if(!job.id)return;
  const rows=await api("/"+job.id+"/results?offset="+offset+"&sort="+$("sort").value);
  $("results").replaceChildren();
  for(const r of rows){
    const tr=document.createElement("tr");
    for(const val of record(r)){const td=document.createElement("td");td.textContent=val;tr.append(td);}
    const td=document.createElement("td"), b=document.createElement("button");b.type="button";b.textContent="JSON";
    b.onclick=()=>wrap(async()=>download("HPR-result-"+r.id+".json",JSON.stringify(await api("/"+job.id+"/result/"+r.id),null,2),"application/json"));
    const pick=document.createElement("button");pick.type="button";pick.textContent="تحلیل";pick.onclick=()=>window.selectOptimizationResult(r.id);
    td.append(b,pick);tr.append(td);$("results").append(tr);
  }
  $("page").textContent=rows.length?(offset+1)+"–"+(offset+rows.length):"0";render();
}
function download(name,data,type){const url=URL.createObjectURL(new Blob([data],{type}));const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}
async function wrap(fn){if(busy)return;busy=true;render();try{await fn();}catch(e){$("status").textContent=e.message;}finally{busy=false;renderButtons();}}
function renderButtons(){$("resetDefaults").disabled=false;$("loadReport").disabled=active()||!job.done;$("startRun").disabled=active();$("pause").disabled=job.status!=="running";$("resume").disabled=job.status!=="paused";$("stop").disabled=!["running","pausing","paused"].includes(job.status);}
$("jumpRisk").onclick=()=>{$("riskPerTrade").scrollIntoView({behavior:"smooth",block:"center"});$("riskPerTrade").focus({preventScroll:true});};
$("resetDefaults").onclick=()=>wrap(async()=>{
  const r=await api("/status"+(job.id?"?job="+job.id:""));
  load(r.defaults,true);
  $("formNotice").textContent="تنظیمات اجرای بعدی بازنشانی شدند؛ داده‌ها، نتایج و اجرای فعلی تغییر نکردند.";
});
form.addEventListener("input",()=>{$("formNotice").textContent="";});
form.addEventListener("submit",e=>{e.preventDefault();wrap(async()=>{window.resetOptimizationReport?.();job=await api("/start",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(config())});offset=0;await table();render();});});
for(const a of ["pause","resume","stop"])$(a).onclick=()=>wrap(async()=>{job=await api("/"+job.id+"/"+a,{method:"POST"});if(a==="resume")window.resetOptimizationReport?.();render();});
$("sort").onchange=()=>wrap(async()=>{offset=0;await table();});
$("prev").onclick=()=>wrap(async()=>{offset=Math.max(0,offset-100);await table();});
$("next").onclick=()=>wrap(async()=>{offset+=100;await table();});
$("refresh").onclick=()=>wrap(table);
$("export").onclick=()=>wrap(async()=>{const rows=await api("/"+job.id+"/results?limit=20000&sort="+$("sort").value);download("HPR-range-optimization-"+job.id+".csv","id,range_bars,max_range_pips,breakout_pips,body_percent,rr,sizing_mode,risk_percent,sizing_rejections,trades,win_rate,net_profit,profit_factor,max_drawdown,max_drawdown_pct,ambiguous_exits\n"+rows.map(r=>record(r).join(",")).join("\n"),"text/csv");download("HPR-range-optimization-"+job.id+"-metadata.json",JSON.stringify(job,null,2),"application/json");});
async function initializeStage(){
  if(stage==="optimization") return;
  const titles={advanced:"Advanced Scenario Selection",final:"Final Validation",reports:"Reports"};
  $("stageTitle").textContent=titles[stage];
  document.title="HPR · "+titles[stage];
  $("stageJobs").removeAttribute("hidden");
  const response=await fetch("historical/workflow/"+stage+"/jobs");
  if(!response.ok) throw Error("فهرست اجراها در دسترس نیست.");
  const jobs=await response.json();
  for(const entry of jobs) $("stageJob").add(new Option(dates(entry.start)+" تا "+dates(entry.end)+" · "+entry.id,entry.id));
  $("stageJob").onchange=()=>location.assign(stageLink(stage,$("stageJob").value));
  if(!jobs.length){$("stageNotice").textContent="هنوز هیچ Job آمادهٔ این مرحله نیست.";return;}
  if(job.id&&!jobs.some(entry=>entry.id===job.id)){$("stageNotice").textContent="Job درخواستی آمادهٔ این مرحله نیست.";return;}
  job.id ||= jobs[0].id;
  $("stageJob").value=job.id;
  await poll();
  if(stage==="reports"||stage==="final") await $("loadReport").onclick();
  if(stage==="final") await window.loadFinalHandoff?.();
}
(async function loop(){if(!busy&&(stage==="optimization"||initialized)){try{await poll();}catch(e){$("status").textContent=e.message;}}setTimeout(loop,2000);})();

initializeStage().catch(error=>{$("stageNotice").textContent=error.message;});
