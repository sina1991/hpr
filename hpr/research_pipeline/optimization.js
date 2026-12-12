"use strict";
let optJob=null,optRun=null,optOffset=0,optSelected=new Map(),optPoll=null,optBusy=false,optSeq=0,optRendered=null;
const optPath=(job,tail)=>"jobs/"+encodeURIComponent(job)+"/optimization/"+tail;
const optNum=v=>v==null?"—":Number(v).toLocaleString("en-US",{maximumFractionDigits:4});
function optMessage(s){$("opt-message").textContent=s;}
function renderOptimizationPackage(card,p){
 card.append(el("p",optNum(p.results.count)+" ترکیب آموزش · OOS اجرا نشده"),el("p","Training SHA256: "+p.training.sha256,"meta"),
 el("p","Manifest SHA256: "+p.results.manifest_sha256,"meta"),el("p","سودآور: "+optNum(p.summary.profitable)+" · بدون معامله: "+optNum(p.summary.no_trades)));
}
function optimizationRender(stage){
 const job=current.job.id,p=stage.incoming[0]?.payload,r=stage.runs[0];
 if(optJob!==job||optRun!==r?.id){optJob=job;optRun=r?.id;optOffset=0;optSelected.clear();optRendered=null;++optSeq;$("opt-table").replaceChildren();optDraw();}
 $("opt-start").disabled=!p||optBusy||stage.status==="sent";
 $("opt-pause").disabled=optBusy||r?.status!=="running";
 $("opt-resume").disabled=optBusy||!["paused","stopped","failed"].includes(r?.status)||stage.status==="sent";
 $("opt-stop").disabled=optBusy||!["running","paused","failed"].includes(r?.status);
 $("opt-info").textContent=p?"همه "+optNum(p.grid.execution_combinations)+" ترکیب طبق بسته قفل‌شده اجرا می‌شود. هیچ داده OOS یا Holdout خوانده نمی‌شود.":"ابتدا بسته تأییدشده Execution Specification را ارسال کنید.";
 const config=$("opt-config");config.replaceChildren();
 if(p){const t=p.partitions.training,c=p.training_config;config.append(el("p",p.dataset.symbol+" · "+p.dataset.source+" · M1 · "+optNum(t.count)+" candles"),el("p",new Date(t.start_utc*1000).toISOString()+" → "+new Date(t.end_exclusive_utc*1000).toISOString()+" (exclusive)","meta"),el("p","Capital: $"+optNum(c.capital)+" · Sizing: "+c.sizing_modes.join(", ")+" · Risk %: "+c.risk_percent.join(", ")+" · Fixed units: "+c.quantity),el("p","Spread: "+c.spread+" · Slippage: "+c.slippage+" · Commission/side: $"+c.commission),el("p","Training quality: "+optNum(p.quality.training.weekday_coverage_pct)+"% weekday coverage · "+p.quality.training.internal_gaps+" gaps"));for(const w of p.warnings)config.append(el("p",w,"notice"));}
 const progress=$("opt-progress");progress.replaceChildren();
 if(r){const pr=r.progress||{};progress.append(el("strong",label(r.status)+" · "+optNum(pr.done||0)+" / "+optNum(pr.total||p?.grid.execution_combinations)),el("p","Elapsed: "+optNum(pr.elapsed_seconds)+" s · ETA: "+(r.status==="running"?optNum(pr.eta_seconds):"—")+" s"));const bar=el("progress","");bar.max=pr.total||1;bar.value=pr.done||0;progress.append(bar);if(r.error)progress.append(el("p",r.error,"notice"));}
 const summary=$("opt-summary");summary.replaceChildren();
 const out=stage.outgoing.find(x=>x.run_id===r?.id);
 if(out){const s=out.payload.summary;summary.append(el("strong",out.status==="sent"?"اجرای Optimization کامل شد · ارسال‌شده به Advanced Scenario Selection":"اجرای Optimization کامل شد · آماده ارسال به Advanced Scenario Selection"),el("p","سودآور: "+s.profitable+" · زیان‌ده: "+s.losing+" · سربه‌سر: "+s.flat+" · بدون معامله: "+s.no_trades),el("p","نتایج فقط آموزش هستند؛ سودآوری تاریخی اعتبار مستقل نیست.","notice"));}
 $("opt-results").hidden=!r;$("opt-exports").hidden=!out;
 if(out){for(const f of ["json","csv"])$("opt-"+f).href=base+optPath(job,r.id+"/export?format="+f);}
 const key=r?.id+":"+r?.progress?.done+":"+r?.status+":"+optOffset+":"+$("opt-sort").value;
 if(r&&key!==optRendered){optRendered=key;optTable();}
 clearTimeout(optPoll);
 if(r?.status==="running")optPoll=setTimeout(()=>optRefresh(job).catch(e=>{optMessage(e.message);optRendered=null;optPoll=setTimeout(()=>{if(current?.job.id===job)optRefresh(job).catch(e=>optMessage(e.message));},3000);}),1400);
}
async function optRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function optAction(action){
 if(optBusy||!current)return;const job=current.job.id,run=optRun;optBusy=true;optimizationRender(current.stages[3]);
 try{const response=await api(optPath(job,action==="start"?"start":run+"/action"),action==="start"?{}:{action});if(current?.job.id!==job)return;optMessage(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان نتایج و پیشرفت حفظ می‌شوند.":"درخواست ثبت شد.");await optRefresh(job);}
 catch(e){if(current?.job.id===job)optMessage(e.message);}
 finally{optBusy=false;if(current&&activeStage==="optimization")optimizationRender(current.stages[3]);}
}
const optMetrics=["trades","net_profit","max_drawdown_pct","profit_factor","win_rate","expectancy","recovery_factor","sharpe_ratio","sortino_ratio","calmar_ratio","equity_stability","ulcer_index","losing_streak","weekly_consistency","monthly_consistency","ambiguous_exits","end_of_data_exits","sizing_rejections"];
async function optTable(){
 const seq=++optSeq,job=optJob,run=optRun;if(!run)return;
 try{
 const d=await api(optPath(job,run+"/results?limit=50&offset="+optOffset+"&sort="+$("opt-sort").value));if(seq!==optSeq||current?.job.id!==job)return;
 const table=$("opt-table");table.replaceChildren();const h=el("tr","");["Curve","ID","گروه و روند","حذف روند","N","Max range","Breakout","Body %","RR","Sizing","Risk %",...optMetrics].forEach(x=>h.append(el("th",x)));table.append(h);
 for(const row of d.rows){const p=row.parameters,tr=el("tr",""),td=el("td",""),check=el("input","");check.type="checkbox";check.checked=optSelected.has(row.id);check.setAttribute("aria-label","Compare scenario "+row.id);check.onchange=async()=>{if(!check.checked){optSelected.delete(row.id);optDraw();return;}if(optSelected.size>=5){check.checked=false;optMessage("حداکثر ۵ ترکیب");return;}optSelected.set(row.id,null);try{const data=await api(optPath(job,run+"/details/"+row.id));if(optJob===job&&optRun===run&&optSelected.has(row.id)){optSelected.set(row.id,data);optDraw();}}catch(e){if(optJob===job&&optRun===run){optSelected.delete(row.id);check.checked=false;optMessage(e.message);}}};td.append(check);tr.append(td);[row.id,trendName(p.trend),row.metrics.trend_rejected??0,p.range_bars,p.max_range_pips,p.breakout_pips,p.body_ratio*100,p.rr,p.sizing_mode,p.risk_percent,...optMetrics.map(k=>row.metrics[k])].forEach(v=>tr.append(el("td",typeof v==="string"?v:optNum(v))));table.append(tr);}
 $("opt-page").textContent=(d.count?optOffset+1:0)+"–"+Math.min(optOffset+50,d.count)+" / "+d.count;$("opt-prev").disabled=optOffset===0;$("opt-next").disabled=optOffset+50>=d.count;
 }catch(e){if(seq===optSeq){optRendered=null;optMessage(e.message);}}
}
function optDraw(){
 const host=$("opt-curves");host.replaceChildren();const rows=[...optSelected.values()].filter(Boolean);if(!rows.length){host.append(el("p","ترکیبی انتخاب نشده است."));return;}
 const colors=["#1887ba","#d87913","#16a06d","#ab62d4","#d94e64"];
 const all=rows.flatMap(r=>r.equity_curve),min=Math.min(...all.map(x=>x.equity)),max=Math.max(...all.map(x=>x.equity)),start=Math.min(...all.map(x=>x.time)),end=Math.max(...all.map(x=>x.time));
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 760 240");svg.setAttribute("role","img");svg.setAttribute("aria-label","Daily equity curves");
 const add=(name,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,name);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,v));if(text)n.textContent=text;svg.append(n);};
 for(let i=0;i<5;i++){const y=20+45*i;add("line",{x1:80,y1:y,x2:740,y2:y,stroke:"#8795a5","stroke-opacity":.35});add("text",{x:5,y:y+4,fill:"currentColor","font-size":12},optNum(max-(max-min)*i/4));}
 rows.forEach((r,i)=>{const points=r.equity_curve.map(x=>(80+(x.time-start)/(end-start||1)*660)+","+(max===min?110:20+(max-x.equity)/(max-min)*180)).join(" ");add("polyline",{points,fill:"none",stroke:colors[i],"stroke-width":2});const line=el("p","Scenario "+r.id+" · Final $"+optNum(r.metrics.final_equity));line.style.color=colors[i];host.append(line);});add("text",{x:80,y:225,fill:"currentColor","font-size":11},new Date(start*1000).toISOString().slice(0,10));add("text",{x:665,y:225,fill:"currentColor","font-size":11},new Date(end*1000).toISOString().slice(0,10));host.prepend(svg);
}
for(const a of ["start","pause","resume","stop"])$("opt-"+a).onclick=()=>optAction(a);
$("opt-sort").onchange=()=>{optOffset=0;optTable();};$("opt-prev").onclick=()=>{optOffset=Math.max(0,optOffset-50);optTable();};$("opt-next").onclick=()=>{optOffset+=50;optTable();};$("opt-clear").onclick=()=>{optSelected.clear();optDraw();optTable();};$("opt-print").onclick=()=>window.print();
