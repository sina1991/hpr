"use strict";
let robJob=null,robRun=null,robPreview=null,robBusy=false,robPoll=null,robOffset=0,robSeq=0,robDetailSeq=0,robRendered=null;
const robPath=(job,tail)=>"jobs/"+encodeURIComponent(job)+"/robustness/"+tail;
const robMsg=v=>$("rob-message").textContent=v;
const robKeys=["min_neighbor_count","min_neighbor_pass_pct","min_neighbor_retention_pct","min_cost_retention_pct","max_stress_dd_pct","train_days","test_days","min_folds","min_fold_trades","min_fold_pass_pct","mc_paths","mc_seed","mc_min_trades","mc_min_positive_pct","mc_max_p95_dd_pct"];
const robNames={sensitivity:"Parameter Sensitivity",cost:"Cost Stress",walk_forward:"Walk Forward",monte_carlo:"Monte Carlo"};
const robPass=v=>v?"Pass":"Fail";
function renderRobustnessPackage(card,p){
 card.append(el("p","آزمون شده: "+p.results.count+" · عبور همه آزمون‌ها: "+p.summary.advance),
 el("p",p.nominated_id==null?"نامزد نهایی وجود ندارد":"نامزد قفل‌شده Final Validation: #"+p.nominated_id),el("p","Manifest: "+p.results.manifest_sha256,"meta"),el("p","Holdout اجرا نشده است."));
}
function robFill(c){for(const k of robKeys)$("rob-"+k).value=c[k];$("rob-walk_mode").value=c.walk_mode;$("rob-stress").value=c.stress.map(p=>[p.spread_ticks,p.slippage_ticks,p.commission_usd].join(", ")).join("\n");robFoldPreview();}
function robConfig(){
 const stress=$("rob-stress").value.trim().split(/\n+/).map(line=>{const a=line.split(",").map(x=>x.trim());if(a.length!==3||a.some(x=>!x||!Number.isFinite(Number(x))))throw Error("هر پروفایل هزینه باید شامل سه عدد با جداکننده ویرگول باشد.");return {spread_ticks:Number(a[0]),slippage_ticks:Number(a[1]),commission_usd:Number(a[2])};});
 return {...Object.fromEntries(robKeys.map(k=>[k,Number($("rob-"+k).value)])),walk_mode:$("rob-walk_mode").value,stress};
}
function robFoldPreview(){
 if(!robPreview)return;
 const days=(robPreview.oos.end_exclusive_utc-robPreview.training.start_utc)/86400,train=Number($("rob-train_days").value),test=Number($("rob-test_days").value);
 $("rob-fold-preview").textContent="پنجره کامل پیش‌بینی‌شده در هر حالت: "+(test>0?Math.max(0,Math.floor((days-train)/test)):"—")+" · ممکن است برخی پنجره‌ها داده یا معامله کافی نداشته باشند.";
}
function robRender(stage){
 const job=current.job.id,p=stage.incoming[0]?.payload,r=stage.runs[0],out=stage.outgoing.find(x=>x.run_id===r?.id);
 if(robJob!==job){robJob=job;robRun=null;robPreview=null;robRendered=null;robOffset=0;++robSeq;++robDetailSeq;
  $("rob-table").replaceChildren();$("rob-detail").replaceChildren();robMsg("");
  if(p)api(robPath(job,"preview")).then(d=>{if(current?.job.id!==job||robJob!==job)return;robPreview=d;robFill(current.stages[6].runs[0]?.parameters||d.defaults);robRender(current.stages[6]);}).catch(e=>{if(current?.job.id===job)robMsg(e.message);});
 }
 $("rob-info").textContent=p?"نامزدهای پذیرفته‌شده OOS: "+p.advance_ids.length+" · Holdout دست‌نخورده":"ابتدا بسته تأییدشده OOS را ارسال کنید.";
 const config=$("rob-config");config.replaceChildren();
 if(robPreview){const d=robPreview,c=d.config;config.append(el("p","Training: "+oosDate(d.training.start_utc)+" → "+oosDate(d.training.end_exclusive_utc)),el("p","OOS: "+oosDate(d.oos.start_utc)+" → "+oosDate(d.oos.end_exclusive_utc)),el("p","سرمایه: $"+oosNum(c.capital)+" · Spread "+c.spread+" · Slippage "+c.slippage+" · Commission/side $"+c.commission+" · Tick "+c.tick_size),el("p","انتهای بازه غیرشامل است؛ هیچ داده Holdout استفاده نمی‌شود."));}
 $("rob-form").hidden=!p||!robPreview;
 for(const k of [...robKeys,"walk_mode","stress"])$("rob-"+k).disabled=!!r;
 $("rob-reset").disabled=!!r||!robPreview;$("rob-start").disabled=robBusy||!robPreview||stage.status==="sent"||r?.status==="running";
 $("rob-start").textContent=r?"بررسی درخواست ثبت‌شده (بدون اجرای دوباره)":"اجرای Robustness و قفل معیارها";
 if(r&&robPreview)robFill(r.parameters);
 $("rob-pause").disabled=robBusy||r?.status!=="running";$("rob-resume").disabled=robBusy||!["paused","failed","stopped"].includes(r?.status)||stage.status==="sent";$("rob-stop").disabled=robBusy||!["running","paused","failed"].includes(r?.status);
 const progress=$("rob-progress");progress.replaceChildren();
 if(r){const pr=r.progress;progress.append(el("strong",label(r.status)+" · "+(pr.phase||"")+" · "+oosNum(pr.done||0)+"/"+oosNum(pr.total)),el("p","Elapsed "+oosNum(pr.elapsed_seconds)+" s · ETA "+oosNum(pr.eta_seconds)+" s"));if(pr.total){const bar=el("progress","");bar.value=pr.done;bar.max=pr.total;progress.append(bar);}if(r.error)progress.append(el("p",r.error,"notice"));}
 const summary=$("rob-summary");summary.replaceChildren();
 if(out){const x=out.payload.summary;summary.append(el("strong",out.decision==="passed"?(out.status==="sent"?"بسته ارسال شده است":"آزمون کامل و نامزد نهایی قفل شد؛ آماده ارسال به Final Validation"):"آزمون کامل شد؛ هیچ نامزد واجد شرایط نیست. آماده ارسال به Final Report"),el("p","عبور هر آزمون: "+Object.entries(robNames).map(([k,n])=>n+" "+x[k]+"/"+x.total).join(" · ")),el("p","عبور هر چهار آزمون: "+x.advance+"/"+x.total),el("p","نامزد نهایی: "+(out.payload.nominated_id??"—")),el("p","قاعده انتخاب ثابت: بیشترین حفظ سود در بدترین هزینه، سپس درصد همسایه‌های موفق، کمترین نرخ قبولی بین حالت‌های Walk Forward (بیشتر بهتر)، صدک ۵ بازده Monte Carlo، کمترین افت OOS و کمترین ID."),el("p","تأیید نهایی هنوز انجام نشده است.","notice"));}
 $("rob-results").hidden=!r;$("rob-exports").hidden=!out;$("rob-partial").hidden=!!out;
 if(r&&robRun!==r.id){robRun=r.id;robOffset=0;robRendered=null;$("rob-detail").replaceChildren();}
 if(out)for(const f of ["json","csv"])$("rob-"+f).href=base+robPath(job,r.id+"/export?format="+f);
 const key=r?.id+":"+r?.progress?.done+":"+r?.status;
 if(r&&key!==robRendered){robRendered=key;robTable();}
 clearTimeout(robPoll);if(r?.status==="running")robPoll=setTimeout(()=>robRefresh(job).catch(e=>{if(current?.job.id===job){robMsg(e.message);robRender(current.stages[6]);}}),1400);
}
async function robRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function robAction(action){
 if(robBusy||!current)return;const job=current.job.id,r=current.stages[6].runs[0];let body;
 try{body=action==="start"?r?.parameters||robConfig():{action};}catch(e){robMsg(e.message);return;}
 robBusy=true;robRender(current.stages[6]);
 try{const response=await api(robPath(job,action==="start"?"start":r.id+"/action"),body);if(current?.job.id!==job)return;robMsg(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان نتیجه و پیشرفت حفظ می‌شود.":"درخواست ثبت شد.");await robRefresh(job);}
 catch(e){if(current?.job.id===job)robMsg(e.message);}finally{robBusy=false;if(current&&activeStage==="robustness")robRender(current.stages[6]);}
}
function robTableWrap(host,headers,rows){const wrap=el("div","","opt-table-wrap"),table=el("table",""),head=el("tr","");table.dir="ltr";headers.forEach(x=>head.append(el("th",x)));table.append(head);for(const row of rows){const tr=el("tr","");row.forEach(x=>tr.append(el("td",oosNum(x))));table.append(tr);}wrap.append(table);host.append(wrap);}
async function robTable(){
 const seq=++robSeq,job=robJob,run=robRun;if(!run)return;
 try{const d=await api(robPath(job,run+"/results?limit=50&offset="+robOffset+"&view="+$("rob-view").value));if(seq!==robSeq||current?.job.id!==job||robRun!==run)return;
 const table=$("rob-table");table.replaceChildren();const h=el("tr","");["ID","Sizing","Risk %","RR","OOS $","Sensitivity %","Cost retention %","WF min pass %","MC positive %","MC p95 DD %","Decision","Details"].forEach(x=>h.append(el("th",x)));table.append(h);
 const nominated=current.stages[6].outgoing[0]?.payload.nominated_id;
 for(const r of d.rows){const p=r.parameters,tr=el("tr",""),mc=r.monte_carlo;[r.id===nominated?"★ "+r.id:r.id,p.sizing_mode,p.risk_percent,p.rr,r.baseline.net_profit,robPass(r.sensitivity.passed)+" · "+oosNum(r.sensitivity.pass_pct),robPass(r.cost.passed)+" · "+oosNum(r.cost.worst_retention_pct),robPass(r.walk_forward.passed)+" · "+oosNum(Math.min(...Object.values(r.walk_forward.modes).map(v=>v.pass_pct))),robPass(mc.passed)+" · "+oosNum(mc.positive_pct),mc.p95_drawdown_pct,robPass(r.advance)].forEach(x=>tr.append(el("td",oosNum(x))));const td=el("td",""),b=el("button","View");b.onclick=()=>robDetail(job,run,r.id);td.append(b);tr.append(td);table.append(tr);}
 $("rob-page").textContent=(d.count?robOffset+1:0)+"–"+Math.min(robOffset+50,d.count)+" / "+d.count;$("rob-prev").disabled=robOffset===0;$("rob-next").disabled=robOffset+50>=d.count;
 }catch(e){if(seq===robSeq)robMsg(e.message);}
}
async function robDetail(job,run,id){
 const seq=++robDetailSeq;
 try{const d=await api(robPath(job,run+"/details/"+id));if(seq!==robDetailSeq||current?.job.id!==job||robRun!==run)return;
 const host=$("rob-detail"),t=d.tests;host.replaceChildren(el("h3","Scenario "+id),el("p",d.advance?"عبور از هر چهار آزمون":"رد: "+d.failure_reasons.map(k=>robNames[k]).join(" · ")),el("p",JSON.stringify(d.parameters),"meta"),el("h3","01 · Parameter Sensitivity"));
 robTableWrap(host,["ID","Axis","Value","Profit $","DD %","Trades","Retention %","Gate"],t.sensitivity.neighbors.map(v=>[v.id,v.axis,v.parameters[v.axis],v.metrics.net_profit,v.metrics.max_drawdown_pct,v.metrics.trades,v.retention_pct,robPass(v.passed)]));
 host.append(el("h3","02 · Cost Stress"));robTableWrap(host,["Spread","Slippage","Commission/side","Profit $","DD %","Trades","Retention %","Gate"],t.cost.profiles.map(v=>[v.spread,v.slippage,v.commission,v.metrics?.net_profit,v.metrics?.max_drawdown_pct,v.metrics?.trades,v.retention_pct,robPass(v.passed)]));
 host.append(el("h3","03 · Walk Forward"));for(const [mode,g] of Object.entries(t.walk_forward.modes)){host.append(el("p",mode+" · "+g.count+" windows · "+oosNum(g.pass_pct)+"% · "+robPass(g.passed)));robTableWrap(host,["Train start UTC","Test start UTC","End exclusive UTC","Train $","Train DD %","Train trades","Test $","Test DD %","Test trades","Gate"],g.folds.map(f=>[oosDate(f.train_start),oosDate(f.test_start),oosDate(f.test_end_exclusive),f.training?.net_profit,f.training?.max_drawdown_pct,f.training?.trades,f.test?.net_profit,f.test?.max_drawdown_pct,f.test?.trades,robPass(f.passed)]));}
 host.append(el("h3","04 · Monte Carlo"));robTableWrap(host,["Status","Trades","Paths","Positive %","P05 return %","Median return %","P95 return %","P95 DD %","Ruin %","Gate"],[[t.monte_carlo.status,t.monte_carlo.trades,t.monte_carlo.paths,t.monte_carlo.positive_pct,t.monte_carlo.p05_return_pct,t.monte_carlo.median_return_pct,t.monte_carlo.p95_return_pct,t.monte_carlo.p95_drawdown_pct,t.monte_carlo.ruin_pct,robPass(t.monte_carlo.passed)]]);
 const details=el("details","");details.append(el("summary","گزارش کامل سناریو و شاخص‌های پایه"),el("pre",JSON.stringify(d,null,2),"meta"));host.append(details);
 }catch(e){if(seq===robDetailSeq)robMsg(e.message);}
}
$("rob-form").onsubmit=e=>{e.preventDefault();robAction("start");};for(const a of ["pause","resume","stop"])$("rob-"+a).onclick=()=>robAction(a);
$("rob-reset").onclick=()=>robFill(robPreview.defaults);
for(const k of ["train_days","test_days","walk_mode"])$("rob-"+k).oninput=robFoldPreview;
$("rob-view").onchange=()=>{robOffset=0;robTable();};
$("rob-prev").onclick=()=>{robOffset=Math.max(0,robOffset-50);robTable();};$("rob-next").onclick=()=>{robOffset+=50;robTable();};$("rob-print").onclick=()=>window.print();
