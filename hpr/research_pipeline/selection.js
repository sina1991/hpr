"use strict";
const selNames={profit:"Net Profit",drawdown:"Minimum Drawdown",profit_factor:"Profit Factor",win_rate:"Win Rate",recovery:"Recovery Factor",expectancy:"Expectancy",sharpe:"Sharpe Ratio",sortino:"Sortino Ratio",calmar:"Calmar Ratio",stability:"Equity Stability",ulcer:"Ulcer Index",trades:"Trade Count",losing_streak:"Losing Streak",monthly:"Monthly Consistency",weekly:"Weekly Consistency",balanced:"Balanced Score",pareto:"Pareto Frontier",neighbors:"Parameter Robustness",cost:"Cost Robustness",consensus:"Consensus Ranking"};
const selDescriptions={profit:"بیشترین سود خالص",drawdown:"کمترین افت درصدی سرمایه",profit_factor:"بیشترین نسبت سود به زیان",win_rate:"بیشترین درصد معاملات برنده",recovery:"سود خالص نسبت به افت دلاری",expectancy:"میانگین سود خالص هر معامله",sharpe:"بازده روزانه نسبت به نوسان",sortino:"بازده روزانه نسبت به نوسان منفی",calmar:"بازده سالانه‌شده نسبت به افت",stability:"پایداری روند سود تحقق‌یافته",ulcer:"کمترین شدت افت روزانه",trades:"بیشترین تعداد معامله",losing_streak:"کمترین زیان متوالی",monthly:"درصد ماه‌های سودآور",weekly:"درصد هفته‌های سودآور",balanced:"ترکیب وزن‌دار رتبه شاخص‌ها",pareto:"سناریوهای غیرمغلوب از نظر سود و افت",neighbors:"میانه سود پارامترهای مجاور",cost:"کمترین سود در پایه و بازتست هزینه‌ها",consensus:"میانگین رتبه متدهای عددی منتخب"};
const selModes={initial_risk:"Fixed Initial Risk",equity_risk:"Dynamic Equity Risk",fixed_volume:"Fixed Volume"};
let selJob=null,selRun=null,selDefaults=null,selBusy=false,selPoll=null,selOffset=0,selSeq=0,selRendered=null;
const selPath=(j,t)=>"jobs/"+encodeURIComponent(j)+"/selection/"+t;
const selMsg=v=>$("sel-message").textContent=v;
const selNum=v=>v==null?"—":typeof v==="number"?v.toLocaleString("en-US",{maximumFractionDigits:4}):String(v);
function renderSelectionPackage(card,p){
 card.append(el("p","Training: "+selNum(p.total)+" · واجد شرایط: "+selNum(p.eligible_count)+" · نامزدها: "+selNum(p.candidate_count)),el("p","Selection SHA256: "+p.artifact.sha256,"meta"),el("p","OOS هنوز اجرا نشده است."));
}
function selCheck(parent,id,name,checked){const l=el("label","","check"),c=el("input","");c.type="checkbox";c.id=id;c.checked=checked;l.append(c,document.createTextNode(name));parent.append(l);}
function selFill(c){
 for(const k of ["min_trades","min_pf","max_drawdown_pct","scope","top_n"])$("sel-"+k).value=c[k];
 for(const k of ["profitable_only","allow_lossless"])$("sel-"+k).checked=c[k];
 for(const k of Object.keys(selNames))$("sel-method-"+k).checked=c.methods.includes(k);
 for(const k of Object.keys(selModes))$("sel-mode-"+k).checked=c.sizing_modes.includes(k);
 for(const k of selDefaults.components)$("sel-weight-"+k).value=c.weights[k]||0;
 $("sel-stress").value=c.stress.map(s=>[s.spread_ticks,s.slippage_ticks,s.commission_usd].join(",")).join("\n");
 $("sel-top_n").disabled=c.scope!=="top_n";
}
function selInit(d){
 selDefaults=d;const methods=$("sel-methods"),modes=$("sel-modes"),weights=$("sel-weights");methods.replaceChildren();modes.replaceChildren();weights.replaceChildren();
 for(const k of d.methods){selCheck(methods,"sel-method-"+k,selNames[k],true);methods.lastElementChild.title=selDescriptions[k];}
 const guide=$("sel-guide");guide.replaceChildren(el("summary","راهنمای ۲۰ روش انتخاب"));for(const k of d.methods)guide.append(el("p",selNames[k]+" · "+selDescriptions[k]));
 for(const k of Object.keys(selModes))selCheck(modes,"sel-mode-"+k,selModes[k],true);
 for(const k of d.components){const l=el("label",selNames[k]),input=el("input","");input.id="sel-weight-"+k;input.type="number";input.min=0;input.max=100;input.step="any";input.required=true;l.append(input);weights.append(l);}
}
function selConfig(){
 const config={methods:Object.keys(selNames).filter(k=>$("sel-method-"+k).checked),sizing_modes:Object.keys(selModes).filter(k=>$("sel-mode-"+k).checked),weights:{},stress:[]};
 for(const k of ["min_trades","min_pf","max_drawdown_pct","top_n"])config[k]=Number($("sel-"+k).value);
 for(const k of ["profitable_only","allow_lossless"])config[k]=$("sel-"+k).checked;
 config.scope=$("sel-scope").value;
 for(const k of selDefaults.components)config.weights[k]=Number($("sel-weight-"+k).value);
 if(config.methods.includes("cost")||(config.methods.includes("balanced")&&config.weights.cost>0)){
  for(const line of $("sel-stress").value.trim().split("\n").filter(x=>x.trim())){const parts=line.split(",").map(x=>x.trim());if(parts.length!==3||parts.some(x=>!x||!Number.isFinite(Number(x))))throw Error("هر پروفایل هزینه باید سه عدد معتبر داشته باشد.");config.stress.push({spread_ticks:Number(parts[0]),slippage_ticks:Number(parts[1]),commission_usd:Number(parts[2])});}
 }
 if(!config.methods.length||!config.sizing_modes.length)throw Error("حداقل یک متد و یک روش حجم انتخاب کنید.");
 return config;
}
function selectionRender(s){
 const job=current.job.id,p=s.incoming[0]?.payload,r=s.runs[0],out=s.outgoing.find(x=>x.run_id===r?.id);
 if(selJob!==job){selJob=job;selRun=null;selRendered=null;selOffset=0;selMsg("");selDefaults=null;$("sel-detail").replaceChildren();$("sel-table").replaceChildren();
  api("selection/defaults").then(d=>{if(current?.job.id!==job)return;selInit(d);selFill(r?.parameters||d.config);selectionRender(current.stages[4]);}).catch(e=>selMsg(e.message));
 }
 $("sel-info").textContent=p?"ورودی: "+selNum(p.results.count)+" سناریوی Training · "+p.training_config.sizing_modes.map(k=>selModes[k]).join(" / ")+" · هزینه پایه Spread: "+p.training_config.spread+" / Slippage: "+p.training_config.slippage+" / Commission: "+p.training_config.commission+" USD · Tick: "+p.training_config.tick_size:"ابتدا خروجی Optimization را ارسال کنید.";
 $("sel-form").hidden=!p||!selDefaults;
 const running=r?.status==="running";
 $("sel-start").disabled=!p||selBusy||running||s.status==="sent";$("sel-pause").disabled=selBusy||!running;$("sel-stop").disabled=selBusy||!["running","paused","failed"].includes(r?.status);$("sel-resume").disabled=selBusy||!["paused","failed","stopped"].includes(r?.status)||s.status==="sent";
 const progress=$("sel-progress");progress.replaceChildren();
 if(r){const pr=r.progress;progress.append(el("strong",label(r.status)+" · "+(pr.phase||"")+" · "+(pr.done||0)+"/"+(pr.total||0)));if(pr.total){const bar=el("progress","");bar.value=pr.done;bar.max=pr.total;progress.append(bar);}if(r.error)progress.append(el("p",r.error,"notice"));}
 const summary=$("sel-summary");summary.replaceChildren();
 $("sel-results").hidden=!out;
 if(out){const v=out.payload;summary.append(el("strong",out.decision==="passed"?(out.status==="sent"?"نامزدها ارسال شدند":"انتخاب موفق؛ آماده ارسال به Out-of-Sample"):"هیچ نامزد قابل ارسال نیست؛ آماده ارسال به Final Report"),el("p","کل: "+v.total+" · واجد شرایط: "+v.eligible_count+" · نامزدها: "+v.candidate_count),el("p","دلایل رد (اولین فیلتر): "+Object.entries(v.rejected).map(([k,n])=>({sizing:"روش حجم",trades:"تعداد معامله",profit:"سود",pf_undefined:"PF نامعین",pf:"PF کم",drawdown:"افت زیاد"}[k]||k)+": "+n).join(" · ")));
  if(selRun!==r.id){selRun=r.id;selOffset=0;selRendered=null;const view=$("sel-view");view.replaceChildren(new Option("نامزدهای ارسالی","candidates"));for(const m of v.config.methods)view.append(new Option(selNames[m],m));$("sel-view-mode").replaceChildren(...v.config.sizing_modes.map(k=>new Option(selModes[k],k)));$("sel-method-summary").replaceChildren();for(const [m,g] of Object.entries(v.method_counts))$("sel-method-summary").append(el("p",selNames[m]+": "+Object.entries(g).map(([k,n])=>selModes[k]+": "+n+" · #"+(v.leaders[m][k]??"—")).join(" · ")));for(const f of ["json","csv"])$("sel-"+f).href=base+selPath(job,r.id+"/export?format="+f);}
  if(selRendered!==r.id){selRendered=r.id;selTable();}
 }
 clearTimeout(selPoll);if(running)selPoll=setTimeout(()=>selRefresh(job).catch(e=>{if(current?.job.id===job){selMsg(e.message);selectionRender(current.stages[4]);}}),1300);
}
async function selRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function selAction(action){
 if(selBusy||!current)return;const job=current.job.id,r=current.stages[4].runs[0];let body;
 try{body=action==="start"?selConfig():{action};}catch(e){selMsg(e.message);return;}
 selBusy=true;selectionRender(current.stages[4]);
 try{const response=await api(selPath(job,action==="start"?"start":r.id+"/action"),body);if(current?.job.id!==job)return;selMsg(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان نتیجه یا پیشرفت حفظ می‌شود.":"درخواست ثبت شد.");await selRefresh(job);}
 catch(e){if(current?.job.id===job)selMsg(e.message);}finally{selBusy=false;if(current&&activeStage==="scenario_selection")selectionRender(current.stages[4]);}
}
async function selTable(){
 const seq=++selSeq,job=selJob,run=selRun,method=$("sel-view").value,mode=$("sel-view-mode").value;
 $("sel-view-mode").disabled=method==="candidates";
 try{const d=await api(selPath(job,run+"/results?method="+method+"&mode="+mode+"&offset="+selOffset+"&limit=50"));if(seq!==selSeq||current?.job.id!==job||selRun!==run)return;
 const table=$("sel-table");table.replaceChildren();const h=el("tr","");["Rank","ID","گروه و روند","Sizing","Risk %","Score","Net Profit","DD %","Trades","PF","RR","Qualified","Details"].forEach(x=>h.append(el("th",x)));table.append(h);
 d.rows.forEach((row,i)=>{const tr=el("tr",""),m=row.metrics,p=row.parameters;[method==="candidates"?"—":selOffset+i+1,row.id,trendName(p.trend),p.sizing_mode,p.risk_percent,method==="profit_factor"&&row.score==null?"Lossless":row.score,m.net_profit,m.max_drawdown_pct,m.trades,m.profit_factor,p.rr,row.rejection||"Yes"].forEach(v=>tr.append(el("td",selNum(v))));const td=el("td",""),b=el("button","View");b.onclick=()=>{$("sel-detail").replaceChildren(el("h3","Scenario "+row.id),el("pre",JSON.stringify(row,null,2),"meta"));};td.append(b);tr.append(td);table.append(tr);});
 $("sel-page").textContent=(d.count?selOffset+1:0)+"–"+Math.min(selOffset+50,d.count)+" / "+d.count;$("sel-prev").disabled=selOffset===0;$("sel-next").disabled=selOffset+50>=d.count;
 }catch(e){if(seq===selSeq)selMsg(e.message);}
}
$("sel-form").onsubmit=e=>{e.preventDefault();selAction("start");};
for(const a of ["pause","resume","stop"])$("sel-"+a).onclick=()=>selAction(a);
$("sel-all").onclick=()=>Object.keys(selNames).forEach(k=>$("sel-method-"+k).checked=true);
$("sel-none").onclick=()=>Object.keys(selNames).forEach(k=>$("sel-method-"+k).checked=false);
$("sel-reset").onclick=()=>selFill(selDefaults.config);
$("sel-scope").onchange=()=>{$("sel-top_n").disabled=$("sel-scope").value!=="top_n";};
for(const k of ["view","view-mode"])$("sel-"+k).onchange=()=>{selOffset=0;$("sel-detail").replaceChildren();selTable();};
$("sel-prev").onclick=()=>{selOffset=Math.max(0,selOffset-50);selTable();};$("sel-next").onclick=()=>{selOffset+=50;selTable();};$("sel-print").onclick=()=>window.print();
