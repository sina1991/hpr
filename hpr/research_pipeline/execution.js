"use strict";
const EXEC_MODES=["initial_risk","equity_risk","fixed_volume"];
const EXEC_DATES=["start","end_exclusive","oos_start"];
const EXEC_NUMBERS=["capital","fixed_lots","contract_size","lot_step","min_lot","max_lot","pip_size","tick_size","spread","slippage","commission","min_candles","min_weekdays","min_daily_coverage_pct","max_daily_gap_minutes","min_eligible_windows"];
const EXEC_ISSUES={minimum_candles:"تعداد کندل کمتر از حداقل",minimum_weekdays:"روزهای کاری ناکافی",minimum_contiguous_windows:"پنجره‌های پیوسته ناکافی",weekday_coverage_or_gap:"پوشش یا شکاف روز کاری نامعتبر"};
let execDefaults=null,execJob=null,execBusy=false,execLocked=false,execReviewed=null,execPoll=null;
const execPath=(job,action)=>"jobs/"+encodeURIComponent(job)+"/execution/"+action;
const execMessage=v=>$("execution-message").textContent=v;
const enumModes=()=>EXEC_MODES.filter(m=>$("exec-mode-"+m).checked);
function execNum(value){return parseStrategyNumber(value);}
function executionConfig(){
 if(!execDefaults)throw Error("تنظیمات ورودی هنوز آماده نیستند.");
 const modes=enumModes();if(!modes.length)throw Error("حداقل یک روش حجم انتخاب کنید.");
 const c={sizing_modes:modes,risk_percent:modes.some(m=>m!=="fixed_volume")?asciiNumber($("exec-risk_percent").value).split(",").map(execNum):[1]};
 for(const key of EXEC_DATES)c[key]=$("exec-"+key).value;
 for(const key of EXEC_NUMBERS)c[key]=key==="fixed_lots"&&!modes.includes("fixed_volume")?null:execNum($("exec-"+key).value);
 return c;
}
function executionButtons(){
 const enabled=!!execDefaults&&!execBusy&&!execLocked&&!!current?.stages.find(s=>s.id==="backtest_quality")?.incoming.length;
 const modes=enumModes();
 for(const key of [...EXEC_DATES,...EXEC_NUMBERS])$("exec-"+key).disabled=!enabled||(key==="fixed_lots"&&!modes.includes("fixed_volume"));
 $("exec-risk_percent").disabled=!enabled||!modes.some(m=>m!=="fixed_volume");
 for(const mode of EXEC_MODES)$("exec-mode-"+mode).disabled=!enabled;
 $("execution-reset").disabled=!enabled;$("execution-preview").disabled=!enabled;
 $("execution-save").disabled=!enabled||!execReviewed;
}
function executionCount(){
 const graph=$("exec-split-chart");graph.replaceChildren();
 const a=Date.parse($("exec-start").value+"T00:00Z"),b=Date.parse($("exec-end_exclusive").value+"T00:00Z"),s=Date.parse($("exec-oos_start").value+"Z");
 if(a<s&&s<b){
  for(const [name,n,cls] of [["Training",s-a,"split-train"],["OOS",b-s,"split-oos"]]){
   const v=el("div",name+" · "+Number((n/86400000).toFixed(2))+"d",cls);v.style.flexBasis=(n/(b-a)*100)+"%";graph.append(v);
  }
 }
 try{
  const c=executionConfig(),m=c.sizing_modes.reduce((n,k)=>n+(k==="fixed_volume"?1:c.risk_percent.length),0),count=execDefaults.strategy_combinations*m;
  $("execution-count").textContent=strategyNumber(count);
  $("execution-formula").textContent=execDefaults.strategy_combinations+" × "+m+" = "+count+(count>execDefaults.max_combinations?" · بیش از حد موتور":" · تعداد سناریوهای مستقل، بدون اجرای OOS");
 }catch(e){$("execution-count").textContent="—";$("execution-formula").textContent=e.message;}
}
function executionFill(c){
 for(const key of [...EXEC_DATES,...EXEC_NUMBERS])$("exec-"+key).value=c[key]==null?"1":c[key];
 $("exec-risk_percent").value=c.risk_percent.join(", ");
 for(const mode of EXEC_MODES)$("exec-mode-"+mode).checked=c.sizing_modes.includes(mode);
 execReviewed=null;$("execution-preview-result").replaceChildren();executionCount();executionButtons();
}
function qualityCard(name,report,part,details=true){
 const box=el("div","","quality-card "+(report.decision==="passed"?"quality-pass":"quality-fail"));
 box.append(el("strong",name+" · "+label(report.decision)),
  el("p",strategyNumber(report.count)+" کندل · "+strategyNumber(report.weekday_days)+" روز کاری · پوشش "+(report.weekday_coverage_pct??"—")+"%"),
  el("p","شکاف‌های داخلی: "+strategyNumber(report.internal_gaps)+" · بدترین شکاف روز کاری: "+strategyNumber(report.worst_weekday_gap_minutes)+" دقیقه"),
  el("p","طولانی‌ترین پنجره پیوسته: "+strategyNumber(report.longest_contiguous_bars)+" · پنجره‌های قابل استفاده: "+strategyNumber(report.eligible_contiguous_windows)),
  el("p","Snapshot SHA256: "+part.sha256,"meta"));
 if(report.issues.length)box.append(el("p","علت: "+report.issues.map(x=>EXEC_ISSUES[x]||x).join("؛ ")));
 if(details){
  const summary=el("details",""),wrap=el("div","","strategy-table-wrap"),table=el("table","","strategy-table"),head=el("tr","");
  ["UTC day","Bars","Coverage %","Max gap min","Status"].forEach(x=>head.append(el("th",x)));table.append(head);
  for(const row of report.daily){const line=el("tr","");[row.date,row.count,row.coverage_pct,row.largest_missing_minutes,row.status].forEach(v=>line.append(el("td",String(v))));table.append(line);}
  wrap.append(table);summary.append(el("summary","جزئیات روزهای کاری"),wrap);box.append(summary);
 }
 return box;
}
function renderExecutionPackage(card,p){
 card.append(el("p",strategyNumber(p.grid.execution_combinations)+" ترکیب اجرایی · "+label(p.quality_decision)),
 el("p","Strategy ID: "+p.strategy_package_id,"meta"),
 el("p","هیچ Optimization یا Backtest اجرا نشده است."));
 for(const kind of ["training","oos"])card.append(qualityCard(kind==="training"?"Training":"OOS",p.quality[kind],p.partitions[kind],false));
}
function executionShowPreview(p){
 const out=$("execution-preview-result");out.replaceChildren();
 const top=el("div","","quality-card "+(p.quality_decision==="passed"?"quality-pass":"quality-fail"));
 top.append(el("strong",p.quality_decision==="passed"?"کنترل کیفیت محیط اجرا موفق":"داده ناکافی؛ مجاز به Optimization نیست"),
 el("p",strategyNumber(p.grid.execution_combinations)+" ترکیب اجرایی · "+p.grid.sizing_multiplier+" حالت حجم/ریسک"),
 el("p","در صورت ناکافی بودن داده، فقط بسته گزارش عدم تأیید صادر می‌شود."));
 out.append(top);
 for(const kind of ["training","oos"])out.append(qualityCard(kind==="training"?"Training":"OOS",p.quality[kind],p.partitions[kind]));
 for(const w of p.warnings)out.append(el("p",w,"notice"));
}
async function executionRefresh(job){
 const result=await api("jobs/"+encodeURIComponent(job));if(current?.job.id===job){current=result;render();}
}
function renderExecutionRun(box,r,stage){
 if(r.engine_version!=="execution-spec-1")return;
 if(r.progress?.combinations)box.append(el("p",strategyNumber(r.progress.combinations)+" ترکیب · "+label(r.progress.decision)));
 if(["paused","failed","stopped"].includes(r.status)&&stage.status!=="sent"){
  const b=el("button","ادامه همان کنترل کیفیت");b.onclick=async()=>{b.disabled=true;const job=current.job.id;try{await api(execPath(job,r.id+"/resume"),{});if(current?.job.id===job){execMessage("کنترل کیفیت بازیابی شد.");await executionRefresh(job);}}catch(e){if(current?.job.id===job)execMessage(e.message);b.disabled=false;}};box.append(b);
 }
}
function executionRender(stage){
 const job=current.job.id,received=stage.incoming[0];
 $("execution-wait").hidden=!!received;$("execution-form").hidden=!received;execLocked=stage.status==="sent";
 if(execJob!==job){
  execJob=job;execDefaults=null;execReviewed=null;execMessage("");$("execution-preview-result").replaceChildren();executionButtons();
  if(received)api(execPath(job,"defaults")).then(d=>{
   if(current?.job.id!==job)return;
   execDefaults=d;
   for(const key of [...EXEC_DATES,"min_candles","min_weekdays","min_daily_coverage_pct","max_daily_gap_minutes","min_eligible_windows"])
    $("exec-"+key).readOnly=!!d.quality_locked;
   $("exec-range-info").textContent="Dataset: "+d.research_start+" → "+d.research_end_exclusive+(d.quality_locked?" · مرزها و معیارها در Historical Data قفل شده‌اند.":d.range_truncated?" · پیش‌فرض محدود به ۹۳ روز پایانی؛ بازه را می‌توانید تغییر دهید.":"");
   for(const key of ["start","end_exclusive"]){$("exec-"+key).min=d.research_start;$("exec-"+key).max=d.research_end_exclusive;}
   const saved=current.stages.find(s=>s.id==="backtest_quality");const config=saved.outgoing.find(p=>p.status==="sent")?.payload.config||saved.runs.find(r=>r.engine_version==="execution-spec-1")?.parameters;
   executionFill(config||d.config);
  }).catch(e=>{if(current?.job.id===job)execMessage(e.message);});
 }
 executionButtons();clearTimeout(execPoll);
 if(stage.runs.some(r=>r.status==="running"))execPoll=setTimeout(()=>{if(current?.job.id===job)executionRefresh(job).catch(e=>execMessage(e.message));},1500);
}
async function executionAction(action){
 if(execBusy||execLocked||!current)return;const job=current.job.id;let c;
 try{c=executionConfig();}catch(e){execMessage(e.message);return;}
 const signature=JSON.stringify(c);
 if(action==="start"&&execReviewed!==signature){execMessage("ابتدا تنظیمات فعلی را پیش‌نمایش کنید.");return;}
 execBusy=true;executionButtons();
 try{
  const data=await api(execPath(job,action),c);if(current?.job.id!==job)return;
  if(action==="preview"){execReviewed=signature;executionShowPreview(data);execMessage(data.quality_decision==="passed"?"آماده ثبت بسته معتبر.":"کنترل کیفیت ناموفق؛ می‌توانید تنظیمات را اصلاح یا بسته نتیجه را ثبت کنید.");}
  else {execMessage(data.duplicate?"این درخواست قبلاً ثبت شده است · "+label(data.run.status):data.run.progress?.decision==="passed"?"بسته آماده ارسال به Optimization است.":"نتیجه کنترل کیفیت ثبت شد؛ فقط ارسال به Final Report مجاز است.");await executionRefresh(job);}
 }catch(e){if(current?.job.id===job)execMessage(e.message);}
 finally{execBusy=false;if(current&&activeStage==="backtest_quality")executionButtons();}
}
$("execution-form").addEventListener("input",()=>{execReviewed=null;$("execution-preview-result").replaceChildren();executionCount();executionButtons();});
$("execution-form").addEventListener("submit",e=>{e.preventDefault();executionAction("start");});
$("execution-preview").addEventListener("click",()=>executionAction("preview"));
$("execution-reset").addEventListener("click",()=>{if(execDefaults){executionFill(execDefaults.config);execMessage("پیش‌فرض‌ها بازیابی شدند.");}});
