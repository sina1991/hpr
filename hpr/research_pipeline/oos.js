"use strict";
let oosJob=null,oosRun=null,oosPreview=null,oosBusy=false,oosPoll=null,oosOffset=0,oosSeq=0,oosDetailSeq=0,oosRendered=null;
const oosPath=(job,tail)=>"jobs/"+encodeURIComponent(job)+"/oos/"+tail;
const oosNum=v=>v==null?"—":typeof v==="number"?v.toLocaleString("en-US",{maximumFractionDigits:4}):String(v);
const oosDate=t=>new Date(t*1000).toISOString().replace("T"," ").slice(0,16)+" UTC";
const oosMsg=v=>$("oos-message").textContent=v;
const oosKeys=["min_trades","min_pf","max_drawdown_pct"];
const oosReasons={trades:"تعداد معامله ناکافی",profit:"سود خالص غیرمثبت",pf_undefined:"PF نامعین",pf:"PF کمتر از حداقل",drawdown:"افت بیش از حد",sizing:"روش حجم"};
function renderOOSPackage(card,p){
 card.append(el("p","OOS: "+oosNum(p.results.count)+" نامزد · آماده Robustness: "+oosNum(p.summary.advance)),el("p","OOS SHA256: "+p.oos.sha256,"meta"),el("p","Manifest: "+p.results.manifest_sha256,"meta"),el("p","Holdout اجرا نشده است."));
}
function oosFill(config){for(const k of oosKeys)$("oos-"+k).value=config[k];$("oos-allow_lossless").checked=config.allow_lossless;}
function oosConfig(){return Object.fromEntries([...oosKeys.map(k=>[k,Number($("oos-"+k).value)]),["allow_lossless",$("oos-allow_lossless").checked]]);}
function oosRender(stage){
 const job=current.job.id,p=stage.incoming[0]?.payload,r=stage.runs[0],out=stage.outgoing.find(x=>x.run_id===r?.id);
 if(oosJob!==job){oosJob=job;oosRun=null;oosPreview=null;oosRendered=null;oosOffset=0;++oosSeq;++oosDetailSeq;
  $("oos-table").replaceChildren();$("oos-methods").replaceChildren();$("oos-detail").replaceChildren();oosMsg("");
  if(p)api(oosPath(job,"preview")).then(d=>{if(current?.job.id!==job||oosJob!==job)return;oosPreview=d;oosFill(current.stages[5].runs[0]?.parameters||d.defaults);oosRender(current.stages[5]);}).catch(e=>{if(current?.job.id===job)oosMsg(e.message);});
 }
 $("oos-info").textContent=p?"نامزدهای ثابت: "+oosNum(p.candidate_count)+" · دامنه: "+p.config.scope+" · Holdout دست‌نخورده":"ابتدا بسته تأییدشده Candidate Set را ارسال کنید.";
 const config=$("oos-config");config.replaceChildren();
 if(oosPreview){const d=oosPreview,c=d.config;config.append(el("p","Training: "+oosDate(d.training.start_utc)+" → "+oosDate(d.training.end_exclusive_utc)+" · "+oosNum(d.training.count)+" M1"),el("p","OOS: "+oosDate(d.oos.start_utc)+" → "+oosDate(d.oos.end_exclusive_utc)+" · "+oosNum(d.oos.count)+" M1"),el("p","پایان بازه غیرشامل است. کیفیت OOS ثبت‌شده: "+oosNum(d.quality.weekday_coverage_pct)+"% · "+d.quality.internal_gaps+" شکاف"),el("p","Initial capital: $"+oosNum(c.capital)+" · Spread "+c.spread+" · Slippage "+c.slippage+" · Commission/side $"+c.commission),el("p","Snapshot SHA256: "+d.oos.sha256,"meta"));}
 $("oos-form").hidden=!p||!oosPreview;
 const locked=!!r;for(const k of [...oosKeys,"allow_lossless"])$("oos-"+k).disabled=locked;
 $("oos-reset").disabled=locked||!oosPreview;$("oos-start").disabled=oosBusy||!oosPreview||stage.status==="sent"||r?.status==="running";
 $("oos-start").textContent=locked?"بررسی درخواست ثبت‌شده (بدون اجرای دوباره)":"اجرای OOS و قفل معیارها";
 if(r&&oosPreview)oosFill(r.parameters);
 $("oos-pause").disabled=oosBusy||r?.status!=="running";$("oos-resume").disabled=oosBusy||!["paused","failed","stopped"].includes(r?.status)||stage.status==="sent";$("oos-stop").disabled=oosBusy||!["running","paused","failed"].includes(r?.status);
 const progress=$("oos-progress");progress.replaceChildren();
 if(r){const pr=r.progress;progress.append(el("strong",label(r.status)+" · "+(pr.phase||"")+" · "+oosNum(pr.done||0)+"/"+oosNum(pr.total)),el("p","Elapsed "+oosNum(pr.elapsed_seconds)+" s · ETA "+oosNum(pr.eta_seconds)+" s"));if(pr.total){const bar=el("progress","");bar.value=pr.done;bar.max=pr.total;progress.append(bar);}if(r.error)progress.append(el("p",r.error,"notice"));}
 const summary=$("oos-summary");summary.replaceChildren();
 if(out){const x=out.payload.summary;summary.append(el("strong",out.decision==="passed"?(out.status==="sent"?"بسته ارسال شده است":"آزمون کامل و نامزدهای واجد شرایط آماده ارسال به Robustness"):"آزمون کامل شد؛ هیچ نامزد واجد شرایط نیست. آماده ارسال به Final Report"),el("p","آزمون شده: "+x.total+" · سودآور: "+x.profitable+" · بدون معامله: "+x.no_trades+" · عبور OOS: "+x.oos_pass+" · آماده Robustness: "+x.advance),el("p","اکتشافی: "+x.exploratory+" · عبور OOS اکتشافی (بدون مجوز انتقال): "+x.exploratory_oos_pass),el("p","روش‌های حجم: "+Object.entries(x.sizing).map(([k,g])=>selModes[k]+" "+g.passed+"/"+g.total).join(" · ")),el("p","دلایل عدم عبور (ممکن است چند دلیل برای یک نامزد): "+Object.entries(x.failure_reasons).map(([k,n])=>(oosReasons[k]||k)+": "+n).join(" · ")),el("p","قبولی OOS اعتبار نهایی نیست؛ Holdout مستقل هنوز اجرا نشده است.","notice"));oosMethods(x.methods);}
 $("oos-results").hidden=!r;$("oos-exports").hidden=!out;$("oos-partial").hidden=!!out;
 if(r&&oosRun!==r.id){oosRun=r.id;oosOffset=0;oosRendered=null;$("oos-detail").replaceChildren();$("oos-method").replaceChildren(new Option("همه روش‌ها",""),...(p.config.methods||[]).map(k=>new Option(selNames[k],k)));}
 if(out)for(const f of ["json","csv"])$("oos-"+f).href=base+oosPath(job,r.id+"/export?format="+f);
 const key=r?.id+":"+r?.progress?.done+":"+r?.status;
 if(r&&key!==oosRendered){oosRendered=key;oosTable();}
 clearTimeout(oosPoll);if(r?.status==="running")oosPoll=setTimeout(()=>oosRefresh(job).catch(e=>{if(current?.job.id===job){oosMsg(e.message);oosRender(current.stages[5]);}}),1400);
}
function oosMethods(groups){
 const table=$("oos-methods");table.replaceChildren();const h=el("tr","");["Method","Sizing","Tested","Advance","Pass %","Median profit $","Median DD %","Median return/day %","Training leader","Leader OOS $","Leader pass"].forEach(x=>h.append(el("th",x)));table.append(h);
 for(const [m,modes] of Object.entries(groups))for(const [g,x] of Object.entries(modes)){const tr=el("tr","");[selNames[m],selModes[g],x.total,x.passed,x.pass_pct,x.median_profit,x.median_drawdown_pct,x.median_daily_return_pct,x.training_leader?.id,x.training_leader?.net_profit,x.training_leader?x.training_leader.passed?"Yes":"No":null].forEach(v=>tr.append(el("td",oosNum(v))));table.append(tr);}
}
async function oosRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function oosAction(action){
 if(oosBusy||!current)return;const job=current.job.id,r=current.stages[5].runs[0],body=action==="start"?r?.parameters||oosConfig():{action};
 oosBusy=true;oosRender(current.stages[5]);
 try{const response=await api(oosPath(job,action==="start"?"start":r.id+"/action"),body);if(current?.job.id!==job)return;oosMsg(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان نتیجه و پیشرفت حفظ می‌شود.":"درخواست ثبت شد.");await oosRefresh(job);}
 catch(e){if(current?.job.id===job)oosMsg(e.message);}finally{oosBusy=false;if(current&&activeStage==="oos")oosRender(current.stages[5]);}
}
async function oosTable(){
 const seq=++oosSeq,job=oosJob,run=oosRun;if(!run)return;
 try{const d=await api(oosPath(job,run+"/results?limit=50&offset="+oosOffset+"&view="+$("oos-view").value+"&method="+$("oos-method").value+"&mode="+$("oos-mode").value));if(seq!==oosSeq||current?.job.id!==job||oosRun!==run)return;
 const table=$("oos-table");table.replaceChildren();const h=el("tr","");["ID","گروه و روند","حذف روند OOS","Sizing","Risk %","RR","Train profit $","OOS profit $","Train DD %","OOS DD %","Train trades","OOS trades","Train PF","OOS PF","Daily return retention %","Decision","Details"].forEach(x=>h.append(el("th",x)));table.append(h);
 for(const r of d.rows){const t=r.training,v=r.oos,p=r.parameters,tr=el("tr","");[r.id,trendName(p.trend),v.trend_rejected??0,p.sizing_mode,p.risk_percent,p.rr,t.net_profit,v.net_profit,t.max_drawdown_pct,v.max_drawdown_pct,t.trades,v.trades,t.profit_factor,v.profit_factor,r.comparison.return_retention_pct,r.advance?"Pass":!r.candidate.qualified?"Exploratory":"Fail"].forEach(x=>tr.append(el("td",oosNum(x))));const td=el("td",""),b=el("button","View");b.onclick=()=>oosDetail(job,run,r.id);td.append(b);tr.append(td);table.append(tr);}
 $("oos-page").textContent=(d.count?oosOffset+1:0)+"–"+Math.min(oosOffset+50,d.count)+" / "+d.count;$("oos-prev").disabled=oosOffset===0;$("oos-next").disabled=oosOffset+50>=d.count;
 }catch(e){if(seq===oosSeq)oosMsg(e.message);}
}
function oosCurve(host,points,title){
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 760 240");svg.setAttribute("role","img");svg.setAttribute("aria-label",title);
 const min=Math.min(...points.map(x=>x.equity)),max=Math.max(...points.map(x=>x.equity)),start=points[0].time,end=points.at(-1).time;
 const add=(name,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,name);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,v));if(text)n.textContent=text;svg.append(n);};
 for(let i=0;i<5;i++){const y=20+45*i;add("line",{x1:80,y1:y,x2:740,y2:y,stroke:"#8795a5","stroke-opacity":.35});add("text",{x:5,y:y+4,fill:"currentColor","font-size":12},oosNum(max-(max-min)*i/4));}
 add("polyline",{points:points.map(x=>(80+(x.time-start)/(end-start||1)*660)+","+(max===min?110:20+(max-x.equity)/(max-min)*180)).join(" "),fill:"none",stroke:"#1887ba","stroke-width":2});
 add("text",{x:80,y:225,fill:"currentColor","font-size":11},oosDate(start).slice(0,10));add("text",{x:665,y:225,fill:"currentColor","font-size":11},oosDate(end).slice(0,10));host.append(el("h3",title),svg);
}
async function oosDetail(job,run,id){
 const seq=++oosDetailSeq;
 try{const d=await api(oosPath(job,run+"/details/"+id));if(seq!==oosDetailSeq||current?.job.id!==job||oosRun!==run)return;
 const host=$("oos-detail");host.replaceChildren(el("h3","Scenario "+id),el("p",d.advance?"آماده Robustness":(!d.candidate.qualified?"اکتشافی · رد Training: "+(oosReasons[d.candidate.rejection]||d.candidate.rejection):"رد OOS")+" · "+d.failure_reasons.map(k=>oosReasons[k]||k).join(" · ")));
 const wrap=el("div","","opt-table-wrap"),metrics=el("table","","oos-metric-table"),head=el("tr","");["Metric","Training","OOS"].forEach(x=>head.append(el("th",x)));metrics.append(head);
 for(const [name,v] of Object.entries(d.training)){if(name==="trend_reasons")continue;const tr=el("tr","");[name,oosNum(v),oosNum(d.oos.metrics[name])].forEach(x=>tr.append(el("td",x)));metrics.append(tr);}wrap.append(metrics);host.append(wrap,el("p","دو نمودار سرمایه مستقل با مقیاس جداگانه؛ نمونه روزانه، نه منحنی پیوسته M1.","notice"));
 oosCurve(host,d.oos.equity_curve,"OOS Equity · daily close");
 const trRun=current.stages[5].incoming[0].payload.optimization_run_id;
 const train=await api(optPath(job,trRun+"/details/"+id));if(seq!==oosDetailSeq||current?.job.id!==job||oosRun!==run)return;
 oosCurve(host,train.equity_curve,"Training Equity · daily close (independent capital)");
 const details=el("details","");details.append(el("summary","تمام شاخص‌ها، پارامترها و روش‌های انتخاب"),el("pre",JSON.stringify(d,null,2),"meta"));host.append(details);
 }catch(e){if(seq===oosDetailSeq)oosMsg(e.message);}
}
$("oos-form").onsubmit=e=>{e.preventDefault();oosAction("start");};for(const a of ["pause","resume","stop"])$("oos-"+a).onclick=()=>oosAction(a);
$("oos-reset").onclick=()=>oosFill(oosPreview.defaults);
for(const k of ["view","method","mode"])$("oos-"+k).onchange=()=>{oosOffset=0;oosTable();};
$("oos-prev").onclick=()=>{oosOffset=Math.max(0,oosOffset-50);oosTable();};$("oos-next").onclick=()=>{oosOffset+=50;oosTable();};$("oos-print").onclick=()=>window.print();
