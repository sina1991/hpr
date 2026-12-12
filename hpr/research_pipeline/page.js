"use strict";
const $ = id => document.getElementById(id);
const base = "research-pipeline/api/";
const activeStage = location.pathname.split("/stages/")[1] || "historical_data";
let stages = [], current = null, loadSequence = 0;
const labels = {ready:"آماده اجرا", awaiting_input:"منتظر بسته ورودی", running:"در حال اجرا", paused:"متوقف موقت", failed:"خطا", stopped:"متوقف", completed:"اجرا تکمیل شد", sent:"ارسال شد", ready_to_send:"آماده ارسال", not_eligible:"غیرقابل ارسال", not_evaluated:"ارزیابی نشده", passed:"تأیید", insufficient_data:"داده ناکافی", no_qualified_strategy:"بدون سناریوی واجد شرایط"};
const label = key => labels[key] || key;
function el(tag, value, cls) { const n = document.createElement(tag); n.textContent = value; if(cls)n.className=cls; return n; }
async function api(path, body) {
 const response = await fetch(base + path, {method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined,cache:"no-store"});
 if(!response.ok) {const error=await response.json().catch(()=>({})); throw Error(typeof error.detail==="string"?error.detail:Array.isArray(error.detail)?error.detail.map(d=>(d.loc||[]).slice(1).join(".")+": "+d.msg).join("؛ "):"HTTP "+response.status);}
 return response.json();
}
function message(value) {$("message").textContent=value;}
function link(stage, job) {return "research-pipeline/stages/"+stage+(job?"?job="+encodeURIComponent(job):"");}
function renderNav() {
 $("stages").replaceChildren();
 stages.forEach(s=>{const a=el("a",String(s.phase).padStart(2,"0")+" · "+s.title);a.href=link(s.id,current?.job.id);if(s.id===activeStage)a.setAttribute("aria-current","page");const state=current?.stages.find(x=>x.id===s.id);if(state)a.dataset.status=state.status;a.append(el("small",state?label(state.status):"بدون پژوهش"));$("stages").append(a);});
}
function renderPackages(id, packages, incoming) {
 const target=$(id), openGroups=new Set([...target.querySelectorAll("details[data-group][open]")].map(x=>x.dataset.group));
 target.replaceChildren();
 if(!packages.length){target.append(el("p",incoming?"هنوز بسته‌ای وجود ندارد":"هنوز خروجی ثبت نشده است."));return;}
 const visible=incoming?packages:packages.filter(p=>!p.archived);
 const active=visible.find(p=>p.status==="sent")||visible[0];
 function renderCard(p,host,compact=false){
  if(compact){
   const item=el("div","","package"),restore=archiveButton(p);
   item.append(el("p",p.type+" · "+label(p.decision)+" · "+p.id.slice(0,8)),restore);
   host.append(item);return;
  }
  const card=el("article","","package");card.dataset.decision=p.decision;card.append(el("strong",p.type),el("p",(incoming?"آماده استفاده":label(p.status))+" · "+label(p.decision)));
  if(p.payload.dataset_version&&p.payload.partitions&&typeof renderDataset==="function")renderDataset(card,p.payload,p);
  if(p.payload.strategy_spec_version&&typeof renderStrategyPackage==="function")renderStrategyPackage(card,p.payload);
  if(p.payload.execution_spec_version&&typeof renderExecutionPackage==="function")renderExecutionPackage(card,p.payload);
  if(p.payload.optimization_result_version&&typeof renderOptimizationPackage==="function")renderOptimizationPackage(card,p.payload);
  if(p.payload.candidate_set_version&&typeof renderSelectionPackage==="function")renderSelectionPackage(card,p.payload);
  if(p.payload.oos_result_version&&typeof renderOOSPackage==="function")renderOOSPackage(card,p.payload);
  if(p.payload.robustness_result_version&&typeof renderRobustnessPackage==="function")renderRobustnessPackage(card,p.payload);
  if(p.payload.validation_result_version&&typeof renderFinalPackage==="function")renderFinalPackage(card,p.payload);
  if(p.payload.paper_result_version&&typeof renderPaperPackage==="function")renderPaperPackage(card,p.payload);
  const details=el("details","");details.append(el("summary","مشخصات فنی بسته"),el("p","ID: "+p.id+" · "+p.stage+" · "+p.engine_version,"meta"),el("p","SHA256: "+p.sha256,"meta"),el("pre",JSON.stringify(p.payload,null,2),"meta"));card.append(details);
  if(!incoming && p.status==="ready_to_send"&&!(p.payload.quality_plan&&p.decision!=="passed")){const dest=stages.find(s=>s.id===p.destination);const b=el("button","ارسال به "+dest.title,"stage-primary");b.addEventListener("click",async()=>{b.disabled=true;const job=current.job.id;try{const result=await api("jobs/"+job+"/handoff",{package_id:p.id,destination:p.destination});location.href=new URL(link(result.destination,job),document.baseURI).href;}catch(e){message(e.message);b.disabled=false;}});card.append(b);}
  if(!incoming)card.append(archiveButton(p));
  host.append(card);
 }
 function archiveButton(p){
  const button=el("button",p.archived?"بازگردانی":"بایگانی","package-archive");
  button.type="button";
  button.onclick=async()=>{
   button.disabled=true;
   const job=current.job.id;
   try{
    await api("jobs/"+encodeURIComponent(job)+"/packages/"+encodeURIComponent(p.id)+"/archive",{archived:!p.archived});
    const updated=await api("jobs/"+encodeURIComponent(job));
    if(current?.job.id===job){current=updated;render();message(p.archived?"گزارش بازگردانده شد.":"گزارش در نمای شما بایگانی شد.");}
   }catch(error){if(current?.job.id===job){message(error.message);button.disabled=false;}}
  };
  return button;
 }
 function group(key,title,items,compact){
  if(!items.length)return;
  const details=el("details","","package-group");
  details.dataset.group=key;details.open=openGroups.has(key);
  details.append(el("summary",title+" ("+items.length+")"));
  for(const p of items)renderCard(p,details,compact);
  target.append(details);
 }
 if(active)renderCard(active,target);
 else target.append(el("p","خروجی‌های این مرحله در نمای شما بایگانی شده‌اند."));
 group("previous","نسخه‌های دیگر",visible.filter(p=>p!==active),false);
 if(!incoming)group("archive","بایگانی من",packages.filter(p=>p.archived),true);
}
function render() {
 renderNav();$("stage").hidden=!current;$("research-audit").hidden=!current;if(!current)return;
 const s=current.stages.find(x=>x.id===activeStage), spec=stages.find(x=>x.id===activeStage);if(!s)return;
 $("stage-title").textContent=spec.title;$("stage-status").dataset.status=s.status;$("stage-status").textContent=label(s.status)+" · مرحله توسعه "+spec.phase;
 if(s.outgoing.some(p=>p.status==="ready_to_send"&&!p.archived))$("stage-status").textContent+=" · اجرای فنی با موفقیت پایان یافت؛ بسته آماده ارسال است."
 renderPackages("incoming",s.incoming,true);renderPackages("outgoing",s.outgoing,false);
 const live=s.runs.find(run=>run.status==="running")||(activeStage==="historical_data"&&s.runs[0]?.status==="failed"?s.runs[0]:null);
 $("active-run").replaceChildren();
 $("runs").replaceChildren();
 $("run-history").hidden=!s.runs.some(run=>run!==live);
 for(const r of s.runs){
  const box=el("div",label(r.status)+" · Attempt "+r.attempt+" · "+r.id+(r.error?" · "+r.error:""),"run");
  if(activeStage==="historical_data"&&typeof renderHistoricalRun==="function")renderHistoricalRun(box,r,s);
  if(activeStage==="strategy_configuration"&&typeof renderStrategyRun==="function")renderStrategyRun(box,r,s);
  if(activeStage==="backtest_quality"&&typeof renderExecutionRun==="function")renderExecutionRun(box,r,s);
  $(r===live?"active-run":"runs").append(box);
 }
 $("historical-controls").hidden=activeStage!=="historical_data";
 $("strategy-controls").hidden=activeStage!=="strategy_configuration";
 $("execution-controls").hidden=activeStage!=="backtest_quality";
 $("optimization-controls").hidden=activeStage!=="optimization";
 $("selection-controls").hidden=activeStage!=="scenario_selection";
 $("oos-controls").hidden=activeStage!=="oos";
 $("robustness-controls").hidden=activeStage!=="robustness";
 $("final-validation-controls").hidden=activeStage!=="final_validation";
 $("paper-controls").hidden=activeStage!=="forward_paper";
 $("report-controls").hidden=activeStage!=="final_report";
 $("future-notice").hidden=["historical_data","strategy_configuration","backtest_quality","optimization","scenario_selection","oos","robustness","final_validation","forward_paper","final_report"].includes(activeStage);
 if(activeStage==="final_report")reportRender(s);
 if(activeStage==="forward_paper")papRender(s);
 if(activeStage==="final_validation")fvRender(s);
 if(activeStage==="robustness")robRender(s);
 if(activeStage==="oos")oosRender(s);
 if(activeStage==="scenario_selection")selectionRender(s);
 if(activeStage==="optimization")optimizationRender(s);
 if(activeStage==="backtest_quality"&&typeof executionRender==="function")executionRender(s);
 if(activeStage==="strategy_configuration"&&typeof strategyRender==="function")strategyRender(s);
 if(activeStage==="historical_data"&&typeof historicalRender==="function")historicalRender(s);
}
async function load(id) {const seq=++loadSequence;current=null;$("run-history").open=false;$("research-audit").open=false;$("audit-items").replaceChildren();render();$("job-id").textContent="";if(!id)return;const data=await api("jobs/"+encodeURIComponent(id));if(seq!==loadSequence)return;current=data;$("job-id").textContent="Job: "+id;render();}
async function refreshJobs(selected) {const jobs=await api("jobs");$("jobs").replaceChildren(new Option("انتخاب پژوهش",""));jobs.forEach(j=>$("jobs").append(new Option(j.name+" · "+j.id.slice(0,8),j.id)));$("jobs").value=selected||"";await load($("jobs").value);}
$("jobs").addEventListener("change",()=>{const id=$("jobs").value;history.replaceState(null,"",id?location.pathname+"?job="+encodeURIComponent(id):location.pathname);load(id).catch(e=>message(e.message));});
$("create").addEventListener("submit",async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{const job=await api("jobs",{name:$("name").value});$("name").value="";history.replaceState(null,"",location.pathname+"?job="+job.id);await refreshJobs(job.id);message("پژوهش ایجاد شد؛ آماده شروع مرحله اول.");}catch(e){message(e.message);}finally{button.disabled=false;}});
(async()=>{try{stages=await api("stages");renderNav();await refreshJobs(new URLSearchParams(location.search).get("job"));}catch(e){message(e.message);}})();

$("research-audit").addEventListener("toggle",async ()=>{
 const job=current?.job.id;
 if(!$("research-audit").open||!job)return;
 try{
  const log=await api("jobs/"+encodeURIComponent(job)+"/audit");
  if(current?.job.id!==job)return;
  const rows=log.map(row=>el("li",new Date(row.at*1000).toISOString()+" · "+row.action+" · حساب "+row.actor.slice(0,12)));
  $("audit-items").replaceChildren(el("li","سازنده: "+current.job.created_by.slice(0,12)),...rows);
 }catch(e){if(current?.job.id===job)$("audit-items").replaceChildren(el("li",e.message));}
});

// Native validation can reach fields inside an advanced section before submission.
$("stage").addEventListener("invalid",event=>{
 const details=event.target.closest(".stage-advanced");
 if(details)details.open=true;
},true);
