"use strict";
let histDefaults=null, histJob=null, uploadHash=null, pollTimer=null, histBusy=false, latestHistoricalRun=null;
const fmt=n=>n==null?"—":Number(n).toLocaleString("fa-IR");
const setHistMessage=v=>$("hist-message").textContent=v;
const histPath=(job,action)=>"jobs/"+encodeURIComponent(job)+"/historical/"+action;
function historicalDates(){
 const custom=$("hist-period").value==="custom";
 $("hist-custom-dates").hidden=!custom;
 const first=$("hist-start").value, end=Date.parse($("hist-end").value);
 $("hist-date-summary").textContent=first&&Number.isFinite(end)&&Date.parse(first)<end?
  first+" → "+new Date(end-86400000).toISOString().slice(0,10):"—";
}

function toggleHistorical(){
 const csv=$("hist-source").value==="csv", holdout=$("hist-holdout").checked;
 $("hist-csv").hidden=!csv;$("hist-holdout-fields").hidden=!holdout;
 $("hist-holdout-summary").textContent=holdout?"رزرو فعال":"رزرو غیرفعال";
 $("hist-holdout-start").required=holdout;$("hist-holdout-end").required=holdout;
 historicalDates();
}
function dateBeforeMonth(value){
 const [y,m,d]=value.split("-").map(Number);
 const target=new Date(Date.UTC(y,m-2,1));const finalDay=new Date(Date.UTC(target.getUTCFullYear(),target.getUTCMonth()+1,0)).getUTCDate();
 target.setUTCDate(Math.min(d,finalDay));return target.toISOString().slice(0,10);
}
function applySplit(){
 const a=Date.parse($("hist-start").value), b=Date.parse($("hist-end").value);
 if(Number.isFinite(a)&&b-a>=2*86400000)$("hist-oos").value=new Date(a+Math.floor((b-a)/86400000*2/3)*86400000).toISOString().slice(0,10);
}
function applyPreset(){
 if(!histDefaults)return;
 const p=$("hist-period").value;if(p==="custom"){historicalDates();return;}
 $("hist-start").value=p==="1"?histDefaults.one_month_start:histDefaults.start;
 $("hist-end").value=histDefaults.end_exclusive;
 $("hist-holdout-end").value=$("hist-start").value;
 $("hist-holdout-start").value=dateBeforeMonth($("hist-start").value);applySplit();historicalDates();
}
async function historicalSpec(job){
 const form=$("historical-form");
 const invalid=form.querySelector(":invalid");
 if(invalid?.closest("#hist-advanced"))$("hist-advanced").open=true;
 if(!form.reportValidity())throw Error("فیلد مشخص‌شده را بررسی کنید.");

 const source=$("hist-source").value;
 const body={symbol:$("hist-symbol").value,source,start:$("hist-start").value,end_exclusive:$("hist-end").value};
 if(histDefaults?.quality_preflight||$("hist-version-quality").checked){
  if(!$("hist-oos").value){$("hist-advanced").open=true;throw Error("آغاز OOS را مشخص کنید.");}
  Object.assign(body,{oos_start:$("hist-oos").value,min_daily_coverage_pct:Number($("hist-coverage").value),max_daily_gap_minutes:Number($("hist-gap").value)});
 }
 if($("hist-holdout").checked){body.holdout_start=$("hist-holdout-start").value;body.holdout_end_exclusive=$("hist-holdout-end").value;}
 if(source==="csv"){
  if(!$("hist-confirm").checked)throw Error("UTC، نماد و M1 بودن فایل را تأیید کنید.");
  const file=$("hist-file").files[0];
  if(!uploadHash){
   if(!file||file.size>16*1024*1024)throw Error("فایل CSV حداکثر ۱۶ MiB انتخاب کنید.");
   const response=await fetch(base+histPath(job,"upload"),{method:"POST",headers:{"Content-Type":"text/csv"},body:file});
   const data=await response.json();if(!response.ok)throw Error(data.detail||"خطای بارگذاری فایل");if(current?.job.id!==job)throw Error("پژوهش تغییر کرد؛ فایل برای پژوهش قبلی ثبت شد.");uploadHash=data.sha256;
   $("hist-upload-status").textContent="فایل پژوهش ثبت شد · "+fmt(data.count)+" کندل";
  }
  body.csv_sha=uploadHash;body.confirmed=true;
 }
 return body;
}
function renderDataset(card,payload,pack){
 if(payload.data_version)card.append(el("p","نسخهٔ ثابت داده · "+payload.data_version.id+" · SHA256: "+payload.data_version.sha256,"meta"));
 if(pack&&payload.quality_plan&&!payload.data_version&&pack.decision==="passed"&&activeStage==="historical_data"){
  const propose=el("button","ثبت به‌عنوان نسخهٔ پیشنهادی");propose.type="button";
  propose.addEventListener("click",async()=>{propose.disabled=true;const job=current.job.id;try{await api(histPath(job,"versions/"+encodeURIComponent(pack.id)+"/propose"),{});await loadVersions();}catch(e){$("versions-message").textContent=e.message;}finally{propose.disabled=false;}});card.append(propose);
 }
 card.append(el("p",payload.symbol+" · "+payload.source+" · "+payload.period+" · UTC"));
 const snapshotDetails=el("details","","snapshot-details");
 snapshotDetails.append(el("summary","بازه‌ها و اطلاعات Snapshot"));
 for(const [kind,p] of Object.entries(payload.partitions)){
  const box=el("div","","hist-summary");
  box.append(el("strong",kind==="research"?"Research Dataset":"Final Holdout · رزرو مستقل"),
   el("p",p.start+" → "+p.end_exclusive+" (exclusive)","meta"),
   el("p",fmt(p.count)+" کندل بسته · "+fmt(p.days_with_bars)+"/"+fmt(p.total_days)+" روز دارای کندل · "+fmt(p.empty_days.length)+" روز خالی"),
   el("p","شکاف داخلی: "+fmt(p.internal_gaps)+" · دقایق بدون کندل: "+fmt(p.internal_missing_minutes)),
   el("p",p.quality==="passed"?"کنترل ساختاری موفق":"داده ناکافی — "+p.issues.join("؛ ")),
   el("p","Snapshot SHA256: "+p.sha256,"meta"));
  snapshotDetails.append(box);
 }
 const plan=payload.quality_plan;
 if(plan){
  card.append(el("p","آغاز OOS: "+plan.oos_start+" UTC · پوشش روزانه ≥ "+plan.thresholds.min_daily_coverage_pct+"% · شکاف ≤ "+plan.thresholds.max_daily_gap_minutes+" دقیقه"));
  const names=["training","oos","holdout"].filter(name=>payload.quality_reports[name]);
  card.append(el("p",names.map(name=>({training:"Training",oos:"OOS",holdout:"Holdout"})[name]+" · "+label(payload.quality_reports[name].decision)).join(" | ")));
  for(const name of names){
   const report=payload.quality_reports[name];
   if(report.decision==="passed")continue;
   const box=el("div","","hist-summary quality-fail");
   box.append(el("strong","مانع ارسال: "+name.toUpperCase()));
   for(const issue of report.issues){
    if(issue!=="weekday_coverage_or_gap")
     box.append(el("p",({minimum_candles:"تعداد کندل کافی نیست",minimum_weekdays:"روز کاری کافی نیست",minimum_contiguous_windows:"پنجره پیوسته کافی نیست"})[issue]||issue));
   }
   for(const day of report.daily.filter(d=>d.status!=="passed")){
    const reasons=[];
    if(day.coverage_pct<plan.thresholds.min_daily_coverage_pct)reasons.push("پوشش "+day.coverage_pct+"٪ کمتر از حد "+plan.thresholds.min_daily_coverage_pct+"٪");
    if(day.largest_missing_minutes>plan.thresholds.max_daily_gap_minutes)reasons.push("شکاف "+day.largest_missing_minutes+" دقیقه بیشتر از حد "+plan.thresholds.max_daily_gap_minutes);
    if(!day.count&&!reasons.length)reasons.push("روز بدون کندل");
    box.append(el("p",day.date+" · "+reasons.join("؛ ")));
    if(day.gap_start_utc)box.append(el("p",day.gap_start_utc+" → "+day.gap_end_exclusive_utc+" UTC","meta"));
   }
   card.append(box);
  }
  if(names.some(name=>payload.quality_reports[name].decision!=="passed"))
   card.append(el("p","پس از بررسی علت، در تنظیمات پایین همین Job درخواست اصلاح‌شده بسازید."));

 }
 card.append(snapshotDetails);
}
function renderHistoricalRun(box,r,stage){
 const p=r.progress||{};
 if(r.parameters?.ranges?.research){const spec=r.parameters;box.append(el("p",spec.symbol+" · "+spec.source+" · "+spec.ranges.research.start+" → "+spec.ranges.research.end_exclusive,"meta"));}
 if(p.phase)box.append(el("p","وضعیت دریافت: "+({preparing:"آماده‌سازی",waiting_for_cache:"منتظر آزاد شدن کش",downloading:"دریافت",waiting_retry:"محدودیت منبع؛ انتظار",snapshot:"ساخت Snapshot",completed:"تکمیل"}[p.phase]||p.phase)));
 if(p.total){const bar=el("progress","");bar.max=p.total;bar.value=p.done||0;box.append(bar,el("p",fmt(p.done)+"/"+fmt(p.total)+" روز · "+fmt(p.reused_days)+" روز از کش"));}
 if(p.retry_at){box.append(el("p","تلاش "+fmt(p.retry_attempt)+"/"+fmt(p.retry_limit)+" · "+(p.http_status?"HTTP "+p.http_status+" · ":"")+(p.retry_day||"")+" · تلاش بعدی: "+new Date(p.retry_at*1000).toISOString()+" · "+fmt(Math.max(0,Math.ceil(p.retry_at-Date.now()/1000)))+" ثانیه"));}
 if(["failed","paused","stopped"].includes(r.status)&&r.engine_version==="historical-data-1"&&stage.status!=="sent"){
  const b=el("button","ادامه همان درخواست");b.addEventListener("click",async()=>{b.disabled=true;const job=current.job.id;try{await api(histPath(job,r.id+"/resume"),{});$("hist-preview-result").replaceChildren();setHistMessage("ادامه درخواست ثبت شد؛ روزهای موجود دوباره دریافت نمی‌شوند.");await refreshHistoricalJob(job);}catch(e){setHistMessage(e.message);b.disabled=false;}});box.append(b);
 }
}
async function refreshHistoricalJob(job){
 const data=await api("jobs/"+encodeURIComponent(job));
 if(current?.job.id===job){current=data;render();}
}
function restoreHistorical(stage){
 const saved=stage?.runs.find(r=>r.engine_version==="historical-data-1"&&r.parameters?.ranges?.research)?.parameters;
 $("hist-version-quality").checked=!!histDefaults?.quality_preflight||!!saved?.quality_plan;
 $("hist-version-quality").disabled=!!histDefaults?.quality_preflight;
 $("hist-quality-plan").hidden=!$("hist-version-quality").checked;
 $("hist-end").max=histDefaults?.end_exclusive||"";
 $("hist-holdout-end").max=histDefaults?.end_exclusive||"";
 $("hist-coverage").value=saved?.quality_plan?.thresholds.min_daily_coverage_pct??80;
 $("hist-gap").value=saved?.quality_plan?.thresholds.max_daily_gap_minutes??240;
 uploadHash=null;$("hist-file").value="";$("hist-upload-status").textContent="";$("hist-confirm").checked=false;
 $("hist-symbol").value=saved?.symbol||"XAUUSD";$("hist-source").value=saved?.source||"dukascopy";
 if(saved){
  $("hist-start").value=saved.ranges.research.start;$("hist-end").value=saved.ranges.research.end_exclusive;
  const preset=$("hist-end").value===histDefaults?.end_exclusive?
   $("hist-start").value===histDefaults.start?"3":$("hist-start").value===histDefaults.one_month_start?"1":"custom":"custom";
  $("hist-period").value=preset;
  $("hist-holdout").checked=!!saved.ranges.holdout;
  $("hist-holdout-start").value=saved.ranges.holdout?.start||"";$("hist-holdout-end").value=saved.ranges.holdout?.end_exclusive||"";
  if(saved.quality_plan)$("hist-oos").value=saved.quality_plan.oos_start;else applySplit();
  if(saved.csv_sha){uploadHash=saved.csv_sha;$("hist-confirm").checked=true;$("hist-upload-status").textContent="فایل قبلی پژوهش آماده استفاده است.";}
 }else{$("hist-period").value="3";$("hist-holdout").checked=true;applyPreset();}
 toggleHistorical();
}
function historicalRender(stage){
 const job=current.job.id;
 if(histJob!==job){
  histJob=job;$("hist-advanced").open=false;latestHistoricalRun=null;$("hist-preview-result").replaceChildren();setHistMessage("");restoreHistorical(stage);loadVersions();
 }
 const newest=stage.runs[0];
 const marker=newest?newest.id+":"+newest.status:null;
 if(latestHistoricalRun&&marker!==latestHistoricalRun&&newest?.status==="completed"){
  $("hist-preview-result").replaceChildren();
  setHistMessage("");
 }
 latestHistoricalRun=marker;
 $("hist-start-button").disabled=histBusy||stage.status==="sent"||stage.runs.some(r=>r.parameters?.data_version);$("hist-preview").disabled=histBusy;
 clearTimeout(pollTimer);
 if(stage.runs.some(r=>r.status==="running")||stage.runs.some(r=>r.progress?.retry_at>Date.now()/1000&&r.status==="failed")){
  pollTimer=setTimeout(()=>{if(current?.job.id===job)refreshHistoricalJob(job).catch(e=>setHistMessage(e.message));},2000);
 }
}
function renderPreview(data){
 const output=$("hist-preview-result");output.replaceChildren();
 for(const [key,p] of Object.entries(data)){
  const box=el("div","","hist-summary");
  box.append(el("strong",key==="research"?"بازه پژوهش":"Holdout"),el("p",fmt(p.count)+" کندل · "+(p.cached_days==null?"پوشش بر اساس فایل تأییدشده":fmt(p.cached_days)+"/"+fmt(p.total_days)+" روز ذخیره‌شده")));
  if(p.cached_days===p.total_days&&!p.inconsistent_days.length)box.append(el("p","تمام روزها قبلاً دریافت شده‌اند؛ دانلود مجدد انجام نمی‌شود."));
  else if(p.missing_days?.length)box.append(el("p",fmt(p.missing_days.length)+" روز هنوز دریافت نشده است."));
  if(p.inconsistent_days?.length)box.append(el("p","هشدار: تعداد کندل‌های کش ناسازگار است."));
  output.append(box);
 }
}
async function historicalAction(action){
 if(histBusy||!current)return;histBusy=true;const job=current.job.id;historicalRender(current.stages[0]);
 try{
  const spec=await historicalSpec(job);
  if(current?.job.id!==job)return;
  const result=await api(histPath(job,action),spec);
  if(current?.job.id!==job)return;
  if(action==="preview"){renderPreview(result);setHistMessage("بررسی پوشش داده انجام شد.");}
  else {$("hist-preview-result").replaceChildren();setHistMessage(result.duplicate?"این درخواست قبلاً ثبت شده است · "+label(result.run.status)+"؛ از همان نتیجه یا ادامه همان اجرا استفاده کنید.":"درخواست ثبت شد؛ ساخت بسته پس از بررسی داده انجام می‌شود.");await refreshHistoricalJob(job);}
 }catch(e){if(current?.job.id===job)setHistMessage(e.message);}finally{histBusy=false;if(current&&activeStage==="historical_data")historicalRender(current.stages[0]);}
}
$("historical-form").addEventListener("invalid",e=>{
 if(e.target.closest("#hist-advanced"))$("hist-advanced").open=true;
},true);
$("historical-form").addEventListener("submit",e=>{e.preventDefault();historicalAction("start");});
$("hist-preview").addEventListener("click",()=>historicalAction("preview"));
$("hist-source").addEventListener("change",toggleHistorical);
$("hist-holdout").addEventListener("change",toggleHistorical);
$("hist-period").addEventListener("change",applyPreset);
for(const id of ["hist-start","hist-end"])$(id).addEventListener("change",()=>{$("hist-period").value="custom";applySplit();historicalDates();});
$("hist-file").addEventListener("change",()=>{uploadHash=null;$("hist-upload-status").textContent="";});
$("historical-form").addEventListener("change",()=>{$("hist-preview-result").replaceChildren();if(!histBusy)setHistMessage("");});
if(activeStage==="historical_data")api("historical/defaults").then(d=>{histDefaults=d;restoreHistorical(current?.stages[0]);for(const id of ["hist-start","hist-end","hist-holdout-start","hist-holdout-end"])$(id).max=d.end_exclusive;}).catch(e=>setHistMessage(e.message));

$("hist-version-quality").addEventListener("change",()=>{$("hist-quality-plan").hidden=!$("hist-version-quality").checked;});
async function loadVersions(){
 const job=current?.job.id;
 try{
  const data=await api("historical/versions");if(current?.job.id!==job)return;
  const target=$("versions-list");target.replaceChildren();
  if(!data.versions.length)target.append(el("p","هنوز نسخه‌ای پیشنهاد نشده است. کیفیت Training و OOS را ثبت و بستهٔ تأییدشده را پیشنهاد کنید."));
  for(const v of data.versions){
   const d=v.manifest.dataset;
   const active=data.active.find(a=>a.symbol===d.symbol&&a.source===d.source)?.version_id||null;
   const box=el("details","","hist-summary");box.append(el("summary",d.symbol+" · "+d.source+" · "+d.partitions.research.start+" → "+d.partitions.research.end_exclusive+" · "+(active===v.id?"فعال":"پیشنهادی / غیرفعال")));
   box.append(el("p","شناسه و SHA256 نسخه: "+v.id,"meta"));
   renderDataset(box,d);
   const activate=el("button","تأیید و فعال‌سازی نسخه");activate.type="button";activate.disabled=active===v.id;
   activate.addEventListener("click",async()=>{
    if(!confirm("این نسخه برای پژوهش‌های جدید فعال شود؟\n"+d.symbol+" / "+d.source+"\nID / SHA256: "+v.id+"\nپژوهش‌های قبلی همان Snapshot را حفظ می‌کنند."))return;
    activate.disabled=true;try{await api("historical/versions/"+v.id+"/activate",{expected_sha256:v.sha256,confirmed:true,expected_active:active});await loadVersions();}catch(e){$("versions-message").textContent=e.message;activate.disabled=false;}
   });
   const start=el("button","شروع با همین نسخهٔ ثابت");start.type="button";start.disabled=active!==v.id||!!current?.stages[0].runs.length;
   start.addEventListener("click",async()=>{
    if(!current||current.job.id!==job)return;
    if(!confirm("این پژوهش برای همیشه به نسخهٔ زیر متصل شود؟\nID / SHA256: "+v.id))return;
    start.disabled=true;try{await api(histPath(job,"versions/"+v.id+"/start"),{expected_sha256:v.sha256,confirmed:true});await refreshHistoricalJob(job);await loadVersions();}catch(e){$("versions-message").textContent=e.message;start.disabled=false;}
   });
   box.append(activate,start);target.append(box);
  }
 }catch(e){if(current?.job.id===job)$("versions-message").textContent=e.message;}
}
$("versions-refresh").addEventListener("click",loadVersions);
