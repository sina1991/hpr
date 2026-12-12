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
function strategyConfig(){
 if(!strategyDefaults)throw Error("پیش‌فرض‌ها هنوز دریافت نشده‌اند.");
 const config={...strategyDefaults.config,strategy:$("strategy-choice").value};
 for(const key of STRATEGY_EDITABLE){
  const input=$("strat-"+key);
  if(STRATEGY_AXES.includes(key)){
   let values=asciiNumber(input.value).split(",").map(parseStrategyNumber);
   if(key==="body_ratio")values=values.map(n=>n/100);
   if(values.length>30||new Set(values).size!==values.length)throw Error("مقادیر تکراری یا بیش از ۳۰ مقدار در "+key);
   config[key]=values;
  }else config[key]=parseStrategyNumber(input.value);
 }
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
 $("strategy-choice").disabled=!enabled;
 $("strategy-reset").disabled=!enabled;$("strategy-preview").disabled=!enabled;
 $("strategy-save").disabled=!enabled||!strategyReviewed;
}
function strategyCount(){
 try{
  const c=strategyConfig(),counts=STRATEGY_AXES.map(k=>c[k].length),total=counts.reduce((a,b)=>a*b,1);
  $("strategy-count").textContent=strategyNumber(total);
  $("strategy-formula").textContent=counts.join(" × ")+" = "+total;
  $("strategy-count-note").textContent=total>strategyDefaults.max_combinations?"تعداد ترکیب‌ها بیش از ظرفیت موتور فعلی است.":"ترکیب‌های پایه؛ روش حجم و درصد ریسک در این تعداد لحاظ نشده‌اند.";
 }catch(e){$("strategy-count").textContent="—";$("strategy-formula").textContent="";$("strategy-count-note").textContent=e.message;}
}
function strategyFill(config){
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
  strategyJob=job;strategyReviewed=null;strategyMessage("");$("strategy-preview-result").replaceChildren();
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
  if(STRATEGY_AXES.reduce((n,k)=>n*config[k].length,1)>strategyDefaults.max_combinations)throw Error("تعداد ترکیب‌ها بیش از حد مجاز موتور است.");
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
