"use strict";
const STRATEGY_AXES=["range_bars","max_range_pips","breakout_pips","body_ratio","rr"];
const STRATEGY_EDITABLE=[...STRATEGY_AXES,"min_range_pips","sl_buffer_ticks"];
let strategyDefaults=null,strategyJob=null,strategyBusy=false,strategyReviewed=null,strategyLocked=false;
let strategyPoll=null;
const strategyPath=(job,action)=>"jobs/"+encodeURIComponent(job)+"/strategy/"+action;
const strategyMessage=v=>$("strategy-message").textContent=v;
const strategyNumber=n=>Number(n).toLocaleString("fa-IR");
function asciiNumber(text){
 return text.replace(/[۰-۹]/g,c=>String(c.charCodeAt(0)-1776)).replace(/[٠-٩]/g,c=>String(c.charCodeAt(0)-1632)).replace(/٫/g,".").replace(/،/g,",").trim();
}
function parseStrategyNumber(value){
 const baseValue=asciiNumber(value);
 if(!/^-?(?:\d+(?:\.\d*)?|\.\d+)$/.test(baseValue))throw Error("مقدار عددی نامعتبر: "+value);
 const number=Number(baseValue);
 if(!Number.isFinite(number))throw Error("عدد باید متناهی باشد.");
 return number;
}
const trendLabels={A:"قواعد پایه",B:"قیمت نسبت به EMA",C:"شیب EMA",D:"قیمت و شیب",E:"ترتیب EMAها"};
const trendFrames=["M1","M5","M15","M30","H1"];
for(const [group,keys] of [["methods",Object.keys(trendLabels)],["frames",trendFrames]]){
 for(const k of keys){
  const label=el("label","","check"), input=el("input","");
  input.type="checkbox";input.value=k;input.id="trend-"+k;
  label.append(input,document.createTextNode(trendLabels[k]?k+" · "+trendLabels[k]:k));
  $("trend-"+group).append(label);
 }
}
function fillTrend(t){
 $("trend-on").checked=!!t;
 $("trend-panel").hidden=!t;
 const v=t||{methods:["A","D"],frames:["M1"],periods:[5,10,20,30,50,60,100,150,200],slopes:[1,3,5,10],alignment:[10,20,50],neutral:"block",insufficient:"block"};
 for(const group of ["methods","frames"])for(const input of $("trend-"+group).querySelectorAll("input"))input.checked=v[group].includes(input.value);
 for(const key of ["periods","slopes","alignment","neutral","insufficient"])$("trend-"+key).value=v[key];
}
$("trend-pair").onclick=()=>{
 fillTrend({methods:["A","D"],frames:["M1"],periods:[50],slopes:[3],alignment:[10,20,50],neutral:"block",insufficient:"block"});
 $("trend-on").dispatchEvent(new Event("input",{bubbles:true}));
};
function readTrend(){
 $("trend-panel").hidden=!$("trend-on").checked;
 if($("trend-panel").hidden)return false;
 const grid={neutral:$("trend-neutral").value,insufficient:$("trend-insufficient").value};
 for(const group of ["methods","frames"])grid[group]=Array.from($("trend-"+group).querySelectorAll("input:checked"),x=>x.value);
 if(!grid.frames.length||!grid.methods.some(m=>m!=="A"))throw Error("یک تایم‌فریم و حداقل یک روش B تا E انتخاب کنید.");
 for(const key of ["periods","slopes","alignment"]){
  const a=asciiNumber($("trend-"+key).value).split(",").map(parseStrategyNumber);
  const slope=key==="slopes",align=key==="alignment";
  if(a.length>(align?10:30)||align&&a.length<2||new Set(a).size!==a.length||a.some(n=>!Number.isInteger(n)||n<(slope?1:2)||n>(slope?500:2000)))throw Error("فهرست نامعتبر یا تکراری "+key+" · دوره ۲ تا ۲۰۰۰، شیب ۱ تا ۵۰۰");
  grid[key]=a.sort((a,b)=>a-b);
 }
 return grid;
}
function trendCount(t){
 if(!t)return 1;
 return t.methods.reduce((n,m)=>n+(m==="A"?1:t.frames.length*(m==="E"?1:t.periods.length*(m==="B"?1:t.slopes.length))),0);
}
function trendText(t){
 return t.methods.join(" / ")+" · "+t.frames.join(", ")+" · EMA "+t.periods+" · شیب "+t.slopes+" · ترتیب "+t.alignment+" · خنثی "+t.neutral+" · ناکافی "+t.insufficient;
}
function trendName(t){
 return t?[t.method,t.frame,t.periods?.join("/"),t.slope||""].filter(Boolean).join(" · "):"A";
}
function strategyConfig(inspect=false){
 if(!strategyDefaults)throw Error("پیش‌فرض‌ها هنوز دریافت نشده‌اند.");
 const config={...strategyDefaults.config,strategy:$("strategy-choice").value,trend_filter:readTrend()};
 for(const key of STRATEGY_EDITABLE){
  const input=$("strat-"+key);
  if(STRATEGY_AXES.includes(key)){
   let values=asciiNumber(input.value).split(",").map(parseStrategyNumber);
   if(key==="body_ratio")values=values.map(n=>n/100);
   if(values.length>30||new Set(values).size!==values.length)throw Error("مقادیر تکراری یا بیش از ۳۰ مقدار در "+key);
   config[key]=values;
  }else config[key]=parseStrategyNumber(input.value);
 }
 if(inspect)return config;
 for(const v of config.range_bars)if(!Number.isInteger(v)||v<2||v>120)throw Error("تعداد کندل‌ها: عدد صحیح بین ۲ تا ۱۲۰.");
 if(!Number.isInteger(config.sl_buffer_ticks)||config.sl_buffer_ticks<0||config.sl_buffer_ticks>100)throw Error("SL Buffer: عدد صحیح بین ۰ تا ۱۰۰.");
 if(config.min_range_pips<0||config.min_range_pips>100000||config.max_range_pips.some(v=>v<=0||v>100000||v<config.min_range_pips))throw Error("حداقل/حداکثر ارتفاع محدوده نامعتبر است.");
 if(config.breakout_pips.some(v=>v<0||v>100000))throw Error("فاصله شکست باید بین ۰ و ۱۰۰۰۰۰ باشد.");
 if(config.body_ratio.some(v=>v<0||v>1))throw Error("درصد بدنه باید بین ۰ و ۱۰۰ باشد.");
 if(config.rr.some(v=>v<=0||v>100000))throw Error("R:R باید مثبت و حداکثر ۱۰۰۰۰۰ باشد.");
 return config;
}
function strategyUpdateButtons(){
 const hasInput=!!current?.stages.find(s=>s.id==="strategy_configuration")?.incoming.length;
 const enabled=hasInput&&!!strategyDefaults&&!strategyBusy&&!strategyLocked;
 for(const key of STRATEGY_EDITABLE)$("strat-"+key).disabled=!enabled;
 $("trend-on").disabled=!enabled;$("trend-panel").disabled=!enabled;
 $("strategy-choice").disabled=!enabled;
 $("strategy-reset").disabled=!enabled;$("strategy-preview").disabled=!enabled;
 $("strategy-save").disabled=!enabled||!strategyReviewed;
}
function strategyCount(){
 try{
  $("trend-summary").textContent="";
  const c=strategyConfig(),counts=STRATEGY_AXES.map(k=>c[k].length);
  if(c.trend_filter){
   counts.push(trendCount(c.trend_filter));
   $("trend-summary").textContent=trendCount(c.trend_filter)+" حالت ورود · سقف موتور ۲۰۰۰۰ با احتساب حجم";
  }
  const total=counts.reduce((a,b)=>a*b,1);
  $("strategy-count").textContent=strategyNumber(total);
  $("strategy-formula").textContent=counts.join(" × ")+" = "+total;
  $("strategy-count-note").textContent=total>strategyDefaults.max_combinations?"تعداد ترکیب‌ها بیش از ظرفیت موتور فعلی است.":"ترکیب‌های پایه؛ روش حجم و درصد ریسک در این تعداد لحاظ نشده‌اند.";
 }catch(e){$("strategy-count").textContent="—";$("strategy-formula").textContent="";$("strategy-count-note").textContent=e.message;}
}
function strategyFill(config){
 fillTrend(config.trend_filter);
 $("strategy-choice").value=config.strategy;
 for(const key of STRATEGY_EDITABLE){
  let value=config[key];
  if(key==="body_ratio")value=value.map(v=>Number((v*100).toPrecision(12)));
  $("strat-"+key).value=Array.isArray(value)?value.join(", "):String(value);
 }
 strategyReviewed=null;$("strategy-preview-result").replaceChildren();strategyCount();strategyUpdateButtons();
}
function renderStrategyPackage(card,payload){
 const g=payload.grid;
 if(payload.config?.trend_filter)card.append(el("p",trendText(payload.config.trend_filter),"meta"));
 card.append(el("p",payload.strategy+" · "+strategyNumber(g.combination_count)+" ترکیب پایه"),
  el("p",payload.dataset.symbol+" · "+payload.dataset.period+" · "+payload.dataset.research_start+" → "+payload.dataset.research_end_exclusive,"meta"),
  el("p","تعریف پارامترها تأیید شده؛ هنوز هیچ Backtest اجرا نشده است."),
  el("p","Dataset ID: "+payload.dataset.package_id,"meta"),el("p","Grid SHA256: "+g.sha256,"meta"));
}
function renderStrategyRun(box,r,stage){
 if(r.engine_version!=="strategy-config-1")return;
 if(r.progress?.combinations)box.append(el("p",strategyNumber(r.progress.combinations)+" ترکیب بررسی‌شده"));
 if(["paused","failed","stopped"].includes(r.status)&&stage.status!=="sent"){
  const b=el("button","ادامه همان پیکربندی");
  b.onclick=async()=>{b.disabled=true;const job=current.job.id;try{await api(strategyPath(job,r.id+"/resume"),{});if(current?.job.id===job){strategyMessage("پیکربندی بازیابی شد.");await refreshStrategyJob(job);}}catch(e){if(current?.job.id===job)strategyMessage(e.message);b.disabled=false;}};
  box.append(b);
 }
}
async function refreshStrategyJob(job){
 const result=await api("jobs/"+encodeURIComponent(job));if(current?.job.id===job){current=result;render();}
}
function strategyRender(stage){
 const job=current.job.id,received=stage.incoming[0],dataset=received?.payload;
 $("strategy-wait").hidden=!!received;$("strategy-form").hidden=!received;
 strategyLocked=stage.status==="sent";
 if(strategyJob!==job){
  strategyJob=job;loadCatalog(job);strategyReviewed=null;strategyMessage("");$("strategy-preview-result").replaceChildren();
  if(strategyDefaults){const saved=stage.outgoing.find(p=>p.status==="sent")?.payload.config||stage.runs.find(r=>r.engine_version==="strategy-config-1")?.parameters;strategyFill(saved||strategyDefaults.config);}
 }
 $("strategy-market").value=dataset?.symbol?dataset.symbol+" · "+dataset.period:"";
 strategyUpdateButtons();
 clearTimeout(strategyPoll);
 if(stage.runs.some(r=>r.status==="running"))strategyPoll=setTimeout(()=>{if(current?.job.id===job)refreshStrategyJob(job).catch(e=>strategyMessage(e.message));},1500);
}
function showStrategyPreview(data){
 const output=$("strategy-preview-result");output.replaceChildren();
 const summary=el("div","","strategy-summary"),spec=data.specification,g=spec.grid;
 summary.append(el("strong","اعتبارسنجی سمت سرور موفق · "+strategyNumber(g.combination_count)+" ترکیب"),el("p","Dataset: "+spec.dataset.symbol+" · "+strategyNumber(spec.dataset.research_count)+" کندل پژوهش"),el("p","SHA256: "+g.sha256,"meta"),el("p","این فقط تعریف استراتژی است؛ نتیجه سود، زیان یا اعتبار علمی تولید نشده است."));
 for(const w of data.warnings)summary.append(el("p","هشدار: "+w,"notice"));
 if(spec.config.trend_filter)summary.append(el("p",trendText(spec.config.trend_filter),"meta"),
  el("p","Range Breakout شرط روند داخلی ندارد. گروه A قواعد پایه را حفظ می‌کند. روش‌های دیگر فقط پیش از سفارش اعمال می‌شوند."));
 output.append(summary,el("h3","نمونه ۵ ترکیب اول"));
 const wrapper=el("div","","strategy-table-wrap"),table=el("table","","strategy-table");
 const heading=el("tr","");["N","Max Pip","Break Pip","Body %","RR"].forEach(x=>heading.append(el("th",x)));table.append(heading);
 for(const row of data.sample){const tr=el("tr","");STRATEGY_AXES.forEach(k=>tr.append(el("td",String(k==="body_ratio"?Number((row[k]*100).toPrecision(12)):row[k]))));table.append(tr);}
 wrapper.append(table);output.append(wrapper);
}
async function strategyAction(action){
 if(strategyBusy||strategyLocked||!current)return;
 const job=current.job.id;
 let config;
 try{
  config=strategyConfig();
  if(STRATEGY_AXES.reduce((n,k)=>n*config[k].length,trendCount(config.trend_filter))>strategyDefaults.max_combinations)throw Error("تعداد ترکیب‌ها بیش از حد مجاز موتور است.");
 }catch(e){strategyMessage(e.message);return;}
 const signature=JSON.stringify(config);
 if(action==="start"&&strategyReviewed!==signature){strategyMessage("ابتدا تنظیمات فعلی را پیش‌نمایش کنید.");return;}
 strategyBusy=true;strategyUpdateButtons();
 try{
  const result=await api(strategyPath(job,action),config);
  if(current?.job.id!==job)return;
  if(action==="preview"){
   strategyReviewed=signature;showStrategyPreview(result);strategyMessage("پیش‌نمایش تأیید شد؛ اکنون تولید بسته را انتخاب کنید.");
  }else{
   strategyMessage(result.duplicate?"این درخواست قبلاً ثبت شده است · "+label(result.run.status)+"؛ همان نتیجه یا ادامه همان اجرا در دسترس است.":"تعریف استراتژی ثبت شد؛ بسته آماده ارسال به Backtest Quality & Execution است.");
   await refreshStrategyJob(job);
  }
 }catch(e){if(current?.job.id===job)strategyMessage(e.message);}
 finally{strategyBusy=false;if(current&&activeStage==="strategy_configuration")strategyUpdateButtons();}
}
$("strategy-form").addEventListener("input",()=>{strategyReviewed=null;$("strategy-preview-result").replaceChildren();strategyCount();strategyUpdateButtons();});
$("strategy-form").addEventListener("submit",e=>{e.preventDefault();strategyAction("start");});
$("strategy-preview").addEventListener("click",()=>strategyAction("preview"));
$("strategy-reset").addEventListener("click",()=>{if(strategyDefaults){strategyFill(strategyDefaults.config);strategyMessage("پیش‌فرض‌های مورد تأیید بازیابی شد.");}});
if(activeStage==="strategy_configuration")api("strategy/defaults").then(d=>{
 strategyDefaults=d;
 const stage=current?.stages.find(s=>s.id==="strategy_configuration");
 const saved=stage?.outgoing.find(p=>p.status==="sent")?.payload.config||stage?.runs.find(r=>r.engine_version==="strategy-config-1")?.parameters;
 strategyFill(saved||d.config);if(stage)strategyRender(stage);
}).catch(e=>strategyMessage(e.message));

let inventoryData=null, gridRevision=0;
function catalogFields(box, fields){
 for(const [key,p] of Object.entries(fields)){
  const limits=[["minimum","≥"],["maximum","≤"],["exclusiveMinimum",">"],["exclusiveMaximum","<"]]
   .filter(([name])=>name in p).map(([name,sign])=>sign+p[name]).join(" ");
  const value=p.default===null?"خودکار":JSON.stringify(p.default);
  const type=p.type==="integer"?"صحیح":"اعشاری";
  box.append(el("p",key+" · "+(p.grid?"Grid با فهرست صریح":"تک‌مقداری")+" · "+value+" · "+type+" · "+p.unit+" "+limits+(p.nullable?" یا خودکار":"")));
 }
}
function filterCatalog(){
 if(!inventoryData)return;
 const family=$("catalog-family").value, mode=$("catalog-mode").value;
 const q=$("catalog-query").value.trim().toLowerCase();
 const rows=inventoryData.strategies.filter(r=>(!family||family===r.family)&&
  (mode==="all"||(mode==="single"?r.backtest&&!r.optimization:r[mode]))&&
  (r.title+" "+r.id+" "+r.logic).toLowerCase().includes(q));
 $("catalog-count").textContent=strategyNumber(rows.length)+" مورد از "+strategyNumber(inventoryData.strategies.length)+" · قابل انتخاب در این پژوهش "+strategyNumber(rows.filter(r=>r.selectable).length);
 const list=$("catalog-list");list.replaceChildren();
 for(const r of rows){
  const card=el("article","","hist-summary");
  card.append(el("strong",r.family+" · "+r.title),el("p",r.logic));
  if(r.profile==="trend")card.append(el("p","شرط داخلی SMA20 حفظ می‌شود. EMA با همان دوره هم معادل دقیق آن نیست."));
  if(r.id==="moving_average_pullback")card.append(el("p","شرط EMA20 روی پولبک است. ارزیابی دوباره روی کندل تأیید ممکن است نتیجه را تغییر دهد."));
  if(["psar_flip","stochastic_trend_pullback"].includes(r.id))card.append(el("p","شرط داخلی EMA50 حفظ می‌شود. همپوشانی احتمالی به زمان و روش محاسبه بستگی دارد."));
  const paths=["Replay","Backtest","Optimization"].filter(k=>r[k.toLowerCase()]);
  if(r.research)paths.push("گردش پژوهش");
  card.append(el("p","پشتیبانی موتور · "+paths.join(" / ")),
   el("p",(r.selectable?"قابل انتخاب":"اجرا نمی‌شود")+" · "+[r.reason,r.data_issue].filter(Boolean).join(" · "),r.selectable?"catalog-ok":"catalog-blocked"));
  const details=el("details","","stage-advanced");
  details.append(el("summary","پارامترها و قواعد ورود و خروج"),el("p",r.id+" · "+r.detector,"meta"),
   el("p","M1 بسته · حداقل سابقه با تنظیمات پیش‌فرض "+r.warmup+" کندل + ورود بعدی · "+r.condition+(r.volume?" · tick_volume معتبر از آغاز جلسه":"")),
   el("p",r.entry+" · SL "+r.sl+" · TP "+r.tp),el("strong","تنظیمات Replay و Backtest"));
  catalogFields(details,r.parameters);
  if(r.research){
   details.append(el("strong","Grid پژوهش · حداکثر ۳۰ مقدار یکتا در هر محور و ۲۰۰۰۰ ترکیب"),
    el("p","حداکثر ارتفاع نباید کمتر از حداقل باشد. نسبت بدنه در فرم به درصد وارد می‌شود."));
   catalogFields(details,inventoryData.axes);
  }
  card.append(details);
  if(r.selectable){
   const b=el("button","انتخاب برای تنظیم Grid","stage-primary");b.type="button";
   b.onclick=()=>{$("strategy-choice").value=r.id;$("strategy-form").scrollIntoView();};
   card.append(b);
  }
  list.append(card);
 }
}
async function loadCatalog(job){
 clearGridResult();
 inventoryData=null;
 $("catalog-list").replaceChildren();
 $("catalog-source").textContent="در حال بررسی داده پژوهش…";
 $("catalog-count").textContent="";
 $("catalog-query").value="";
 $("catalog-mode").value="all";
 try{
  const data=await api(strategyPath(job,"catalog"));
  if(current?.job.id!==job)return;
  inventoryData=data;
  const s=data.snapshot;
  $("catalog-source").textContent=s?[s.scope,s.version?"ID / SHA256 "+s.version.id:"Dataset بدون نسخه", "Research SHA256 "+s.research_sha256,
   "بیشترین توالی "+s.consecutive,"کندل با حجم مثبت "+s.positive_volume,"بررسی اولیه است. تشکیل الگو و پوشش جلسه در اجرا بررسی می‌شود."].join(" · "):"برای تطبیق داده ابتدا Dataset را ارسال کنید.";
  data.strategies.sort((a,b)=>a.family.localeCompare(b.family,"fa")||a.title.localeCompare(b.title,"fa",{numeric:true}));
  const families=[...new Set(data.strategies.map(r=>r.family))];
  setupBatch(job,data.strategies,families,data.grid.config);
  $("catalog-family").replaceChildren(new Option("همه خانواده‌ها",""),...families.map(f=>new Option(f,f)));
  filterCatalog();
 }catch(e){if(current?.job.id===job)$("catalog-source").textContent=e.message;}
}
for(const id of ["catalog-family","catalog-mode","catalog-query"])$(id).addEventListener("input",filterCatalog);
function clearGridResult(){gridRevision++;$("grid-result").textContent="";}
$("strategy-form").addEventListener("input",clearGridResult);
$("strategy-reset").addEventListener("click",clearGridResult);
$("grid-inspect").onclick=async()=>{
 const revision=++gridRevision;
 try{
  const result=await api("strategy/grid",strategyConfig(true));
  if(revision!==gridRevision)return;
  $("grid-result").textContent="معتبر "+strategyNumber(result.valid)+" · "+result.rejected.map(x=>x.msg||x.axis+"="+x.value+" ("+x.count+") "+x.reason).join(" · ")+(result.blocked?" · ورودی را پیش از ثبت اصلاح کنید":"");
 }catch(e){if(revision===gridRevision)$("grid-result").textContent=e.message;}
};

let batchTimer;
function setupBatch(job,rows,families,defaults){
 clearTimeout(batchTimer);
 const output=$("bout"),history=$("bhistory"),family=$("bf"),items=$("bitems");
 const path="jobs/"+job+"/batch/";
 output.replaceChildren();items.replaceChildren();
 family.replaceChildren(new Option("همه خانواده‌ها",""),...families.map(f=>new Option(f,f)));
 const choices=rows.map(r=>{
  const box=el("div",""),line=el("label","","check"),check=el("input",""),grid=el("div","","field-grid");
  check.type="checkbox";grid.hidden=true;
  const range=r.id==="range_breakout";
  const names=range?["range_bars","max_range_pips","breakout_pips","body_ratio","rr"]:
   Object.keys(r.parameters).filter(k=>!["quantity","spread","capital","commission","slippage","tick_size","pip_size"].includes(k));
  check.onchange=()=>{
   grid.hidden=!check.checked;
   if(!check.checked||grid.childElementCount)return;
   for(const k of names){
    const l=el("label",k),input=el("input","");
    input.dir="ltr";input.dataset.axis=k;
    input.value=range?defaults[k].join(", "):r.parameters[k].default??"";
    l.append(input);grid.append(l);
   }
  };
  line.append(check,document.createTextNode(r.title+" · "+(r.data_issue||"آماده")));
  box.append(line,grid);items.append(box);
  return {r,box,check,grid};
 });
 family.onchange=()=>choices.forEach(x=>x.box.hidden=!!family.value&&family.value!==x.r.family);
 $("ball").onclick=()=>choices.filter(x=>!x.box.hidden).forEach(x=>{x.check.checked=true;x.check.onchange()});
 $("bclear").onclick=()=>choices.forEach(x=>{x.check.checked=false;x.check.onchange()});
 let seq=0;
 async function refresh(){
  const list=await api(path+"list",{});
  if(current?.job.id===job)history.replaceChildren(new Option("برنامه‌های ذخیره‌شده",""),...list.map(x=>new Option(x.id.slice(0,10)+" · "+x.status,x.id)));
 }
 async function act(action,id,offset=0){
  clearTimeout(batchTimer);const request=++seq;
  try{
   const body=action==="preview"?{risk:JSON.parse($("brisk").value),execution:JSON.parse($("bcost").value),trend:readTrend(),grids:Object.fromEntries(choices.filter(x=>x.check.checked).map(x=>[x.r.id,Object.fromEntries([...x.grid.querySelectorAll("input")].filter(i=>i.value.trim()).map(i=>[i.dataset.axis,asciiNumber(i.value).split(/[,،]/).map(parseStrategyNumber)]))]))}:{id,offset};
   if(action==="suite"){
    delete body.offset;
    Object.assign(body,{suite:$("bsuite-mode").value,risk:JSON.parse($("brisk").value),execution:JSON.parse($("bcost").value),trend:readTrend()});
    action="preview";
   }
   const d=await api(path+action,body);
   if(request!==seq||current?.job.id!==job)return;
   const m=d.manifest;
   output.replaceChildren(el("strong",d.status+" · "+d.done+" / "+m.total+" · خطا "+d.failed),
    el("p",m.groups.length+" استراتژی · "+m.variants.length+" حالت ورود · "+m.duplicates+" تکراری · "+m.chunks+" بخش · "+m.candle_visits+" بررسی کندل"),
    el("p","SHA256 "+d.id));
   for(const g of m.groups)output.append(el("p",g.family+" · "+g.strategy+" · "+g.count));
   if(d.error||Object.keys(m.issues).length)output.append(el("pre",d.error||JSON.stringify(m.issues,null,2)));
   const details=el("details","");details.append(el("summary","جزئیات برنامه و داده"),el("pre",JSON.stringify(m,null,2)));output.append(details);
   function button(title,a,n=0){const b=el("button",title);b.onclick=()=>act(a,d.id,n);output.append(b)}
   if(d.status==="pending")button("تأیید همین برنامه","approve");
   if(["approved","paused"].includes(d.status))button("اجرا / ادامه","start");
   if(["approved","paused"].includes(d.status)&&m.variants.length>1&&m.variants.some(v=>v.method==="A"))button("اجرای خودکار تا پایان پایداری","auto_start");
   if(d.status==="running")button("توقف موقت","pause");
   if(d.status==="completed"){
    const report=el("section","");
    const show=el("button","گزارش مقایسه OOS");
    show.onclick=()=>loadBatchReport(path,d.id,report,"report_status");
    output.append(show,report);
    const agentButton=el("button","ایجنت پژوهش و گزارش جامع");
    const agentPanel=el("section","");
    agentButton.onclick=()=>researchAgent(path,d.id,agentPanel,"agent_report");
    output.append(agentButton,agentPanel);
   }
   if(m.suite){
    output.append(el("p",m.requested_strategies+" شناسه · "+Object.keys(m.skipped).length+" ناسازگار با داده"));
    const coverage=el("button","گزارش پوشش استراتژی‌ها");
    const detail=el("pre","");
    coverage.onclick=async()=>{
     try{detail.textContent=JSON.stringify(await api(path+"coverage_report",{id:d.id}),null,2);}
     catch(e){detail.textContent=e.message;}
    };
    output.append(coverage,detail);
   }
   if(offset)button("قبلی","status",offset-50);
   if(offset+50<d.done)button("بعدی","status",offset+50);
   for(const row of d.results){
    const detail=el("details","");
    detail.append(el("summary",row.scenario[0]+" · "+(row.error||row.metrics.trades+" معامله · خالص "+row.metrics.net_profit)),el("pre",JSON.stringify(row,null,2)));output.append(detail);
   }
   if(["running","pausing"].includes(d.status))batchTimer=setTimeout(()=>act("status",d.id,offset),2000);
   if(action!=="status")await refresh();
  }catch(e){output.textContent=e.message}
 }
 $("batch").oninput=e=>{if(!output.contains(e.target)&&e.target!==history){seq++;clearTimeout(batchTimer);output.replaceChildren()}};
 $("bsuite").onclick=()=>act("suite");
 $("bpreview").onclick=()=>act("preview");
 history.onchange=()=>{if(history.value)act("status",history.value)};
 refresh().catch(e=>output.textContent=e.message);
}

async function loadBatchReport(path,id,target,action){
 target.textContent="در حال دریافت گزارش…";
 try{
  const {selection,report}=await api(path+action,{id});
  target.replaceChildren();
  if(report){
   const family=el("select","");
   family.append(new Option("همه خانواده‌ها",""),...[...new Set(report.rows.map(r=>r.family))].map(f=>new Option(f,f)));
   const list=el("div","");
   family.onchange=()=>{
    list.replaceChildren();
    const rows=report.rows.filter(r=>!family.value||r.family===family.value);
    rows.sort((a,b)=>(b.delta?.net_profit??-Infinity)-(a.delta?.net_profit??-Infinity));
    for(const row of rows){
     const details=el("details","");
     const value=row.status==="evaluated"?"تغییر سود خالص "+row.delta.net_profit.toFixed(2):row.status;
     details.append(el("summary",row.strategy+" · "+value),el("pre",JSON.stringify(row,null,2)));
     list.append(details);
    }
   };
   const save=el("button","دریافت گزارش JSON");
   save.onclick=()=>{
    const url=URL.createObjectURL(new Blob([JSON.stringify({selection,report},null,2)],{type:"application/json"}));
    const a=el("a","");a.href=url;a.download="hpr-oos-"+id.slice(0,12)+".json";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
   };
   target.append(el("p","رتبه‌بندی نمایشی بر اساس تغییر سود خالص OOS پس از قفل انتخاب در Training"),family,save,list);
   const holdout=el("section","");
   target.append(holdout);
   const candidates=report.rows.filter(row=>row.status==="evaluated"&&row.filtered.trades>0);
   const existing=await api(path+"holdout_status",{id});
   if(existing?.report){
    holdout.append(el("strong","نتیجه Holdout"),el("pre",JSON.stringify(existing.report,null,2)));
   }else if(candidates.length){
    const select=el("select","");
    for(const row of candidates)select.append(new Option(row.strategy,row.indices[1]));
    if(existing){select.value=existing.nomination.index;select.disabled=true;}
    const confirm=el("input","");confirm.type="checkbox";
    const label=el("label","");label.append(confirm,document.createTextNode(" این بازه قبلاً برای انتخاب بررسی نشده است."));
    const run=el("button","قفل نامزد و اجرای Holdout");
    run.onclick=async()=>{
     if(!confirm.checked)return;
     run.disabled=true;
     try{
      const result=await api(path+"holdout_validate",{id,index:Number(select.value),confirm_unseen:true});
      holdout.replaceChildren(el("strong","نتیجه Holdout"),el("pre",JSON.stringify(result,null,2)));
     }catch(e){holdout.append(el("p",e.message));run.disabled=false;}
    };
    holdout.append(select,label,run);
   }
   family.onchange();
  }else{
   target.append(el("p",selection.pairs.filter(p=>p.indices).length+" جفت از Training قفل شد."));
   const run=el("button","اجرای جفت‌های قفل‌شده روی OOS");
   run.onclick=()=>loadBatchReport(path,id,target,"report_validate");
   target.append(run);
  }
 }catch(e){
  target.textContent=e.message;
  if(action==="report_status"){
   const freeze=el("button","انتخاب و قفل جفت‌ها از Training");
   freeze.onclick=()=>loadBatchReport(path,id,target,"report_nominate");
   target.append(freeze);
  }
 }
}

async function researchAgent(path,id,panel,action){
 panel.textContent="در حال بررسی پژوهش…";
 try{
  const result=await api(path+action,{id});
  if(!panel.isConnected)return;
  const state=result.agent?.status;
  panel.replaceChildren(el("h3","پایداری و رتبه‌بندی"));
  const run=el("button","قفل جفت‌ها، ارزیابی OOS و اجرای چهار آزمون پایداری");
  run.onclick=()=>researchAgent(path,id,panel,"agent_start");
  if(!state||state==="paused")panel.append(run);
  if(result.agent?.error)panel.append(el("p",result.agent.error));
  if(state==="running"){
   panel.append(el("p","در حال ارزیابی · "+result.ranking.length+" سناریو بررسی شد"));
   setTimeout(()=>{if(panel.isConnected)researchAgent(path,id,panel,"agent_report")},4000);
  }
  if(state==="completed"&&!result.ranking.length)panel.append(el("p","جفت قابل ارزیابی پیدا نشد. گزارش OOS را بررسی کنید."));
  panel.append(el("p","ترتیب بر اساس عبور از آزمون‌ها، افت سرمایه کمتر و سود خالص بیشتر در OOS"));
  for(const entry of result.ranking){
   const row=el("details","");
   const title=entry.family+" · "+entry.strategy+" · #"+entry.index+" · "+(entry.passed?"پایدار":"عبور نکرد")+" · "+entry.baseline.trades+" معامله";
   row.append(el("summary",title),el("pre",JSON.stringify(entry,null,2)));
   panel.append(row);
  }
  if(result.holdout?.metrics?.trades){
   const mode=el("select","");
   mode.append(new Option("آینده از فردای UTC","prospective"),new Option("بازپخش روزهای گذشته","replay"));
   const start=el("input",""),end=el("input","");
   start.type=end.type="date";
   const button=el("button",result.paper?"به‌روزرسانی Paper":"قفل بازه و شروع شبیه‌سازی Paper");
   const msg=el("p","");
   if(!result.paper)panel.append(mode,el("label","شروع UTC"),start,el("label","پایان غیرشامل UTC"),end);
   button.onclick=async()=>{
    button.disabled=true;
    try{
     await api(path+"agent_forward",{id,settings:{mode:mode.value,start:start.value,end_exclusive:end.value,confirm_paper:true}});
     await researchAgent(path,id,panel,"agent_report");
    }catch(error){msg.textContent=error.message;button.disabled=false}
   };
   panel.append(button,msg);
   if(result.paper)panel.append(el("pre",JSON.stringify(result.paper,null,2)));
  }
  const download=el("button","دریافت گزارش جامع JSON");
  download.onclick=()=>{
   const a=el("a","");
   a.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));
   a.download="hpr-research-"+id.slice(0,12)+".json";
   a.click();
   setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  panel.append(download);
 }catch(error){panel.textContent=error.message}
}
