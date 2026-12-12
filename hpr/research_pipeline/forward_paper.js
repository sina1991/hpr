"use strict";
let papJob=null,papPreview=null,papRun=null,papBusy=false,papPoll=null,papOffset=0,papSeq=0,papResultSeq=0,papRendered=null,papCsv=null;
const papPath=(job,tail)=>"jobs/"+encodeURIComponent(job)+"/paper/"+tail;
const papMsg=v=>$("pap-message").textContent=v;
const papKeys=["min_trades","min_pf","max_drawdown_pct"],papChecks=["allow_lossless","confirm_paper"];
const papMode=m=>m==="prospective"?"Prospective Paper · delayed daily M1":"Forward Replay · retrospective";
function renderPaperPackage(card,p){card.append(el("p",papMode(p.mode)+" · Simulation only · نامزد #"+p.nominated_id),el("p","روزها: "+p.processed_days+"/"+p.planned_days+" · سود تحقق‌یافته $"+oosNum(p.metrics.net_profit)),el("p","Manifest: "+(p.manifest_sha256||"—"),"meta"),el("p","Artifact SHA256: "+p.artifact.sha256,"meta"));}
function papModeNote(){
 const mode=$("pap-mode").value,d=papPreview;if(!d)return;
 $("pap-mode-note").textContent=mode==="prospective"?"ثبت قبل از شروع روز آینده UTC؛ کندل‌های M1 پس از بسته‌شدن کل روز و حداقل یک ساعت تأخیر دریافت می‌شوند. اجرای تیک زنده نیست؛ تأخیر یا قطعی ثبت می‌شود.":"بازه تاریخی پس از همه داده‌های Research/Holdout؛ بازپخش ترتیبی، نه اجرای زنده یا اثبات استقلال آینده.";
 $("pap-start").min=mode==="prospective"?d.prospective_start:d.earliest;$("pap-end_exclusive").max=mode==="replay"?d.today:"";
 $("pap-csv-upload").hidden=d.dataset.source!=="csv";
}
function papFill(c){$("pap-mode").value=c.mode;$("pap-start").value=c.start;$("pap-end_exclusive").value=c.end_exclusive;for(const k of papKeys)$("pap-"+k).value=c[k];for(const k of papChecks)$("pap-"+k).checked=c[k];papCsv=c.csv_sha;$("pap-csv-info").textContent=papCsv?"SHA256: "+papCsv:"";papModeNote();}
function papConfig(){return {mode:$("pap-mode").value,start:$("pap-start").value,end_exclusive:$("pap-end_exclusive").value,csv_sha:papCsv,...Object.fromEntries([...papKeys.map(k=>[k,Number($("pap-"+k).value)]),...papChecks.map(k=>[k,$("pap-"+k).checked])])};}
function papRender(stage){
 const job=current.job.id,p=stage.incoming[0]?.payload,r=stage.runs[0],out=stage.outgoing.find(x=>x.run_id===r?.id);
 if(papJob!==job){papJob=job;papRun=null;papPreview=null;papRendered=null;papOffset=0;papCsv=null;++papSeq;++papResultSeq;
 for(const id of ["pap-summary","pap-metrics","pap-curve","pap-position","pap-receipts","pap-quality","pap-table","pap-detail"])$(id).replaceChildren();papMsg("");
 if(p)api(papPath(job,"preview")).then(d=>{if(current?.job.id!==job||papJob!==job)return;papPreview=d;papFill(current.stages[8].runs[0]?.parameters||d.defaults);papRender(current.stages[8]);}).catch(e=>{if(current?.job.id===job)papMsg(e.message);});
 }
 const d=papPreview;
 $("pap-info").textContent=!p?"ابتدا بسته پذیرفته‌شده Final Validation را ارسال کنید.":"نامزد قفل‌شده #"+p.nominated_id+" · بدون اتصال بروکر یا سفارش واقعی.";
 const host=$("pap-config");host.replaceChildren();
 if(d){const c=d.config;host.append(el("p",d.dataset.symbol+" · "+d.dataset.source+" · M1 · اولین شروع مجاز پس از تمام داده‌های تاریخی: "+d.earliest+" UTC"),el("p","سرمایه اولیه $"+oosNum(c.capital)+" · "+d.parameters.sizing_mode+" · Risk % "+oosNum(d.parameters.risk_percent)+" · RR "+d.parameters.rr+" · Spread "+c.spread+" · Slippage "+c.slippage+" · Commission/side $"+c.commission));
 const det=el("details","");det.append(el("summary","مشخصات فقط خواندنی نامزد"),el("pre",JSON.stringify(d.parameters,null,2),"meta"));host.append(det);}
 $("pap-form").hidden=!d;
 for(const k of ["mode","start","end_exclusive",...papKeys,...papChecks,"csv-file","upload"])$("pap-"+k).disabled=!!r;
 if(d&&!d.prospective_supported)$("pap-mode").options[0].disabled=true;else $("pap-mode").options[0].disabled=false;
 if(r&&d)papFill(r.parameters);
 $("pap-reset").disabled=!!r||!d;$("pap-start-button").disabled=papBusy||!d||stage.status==="sent"||r?.status==="running";
 $("pap-start-button").textContent=r?"بررسی درخواست ثبت‌شده (بدون اجرا)":"ثبت و اجرای Paper";
 $("pap-pause").disabled=papBusy||r?.status!=="running"||r?.progress?.stop_requested;$("pap-resume").disabled=papBusy||!["paused","failed","stopped"].includes(r?.status)||stage.status==="sent";$("pap-stop").disabled=papBusy||!["running","paused","failed","stopped"].includes(r?.status)||r?.progress?.stop_requested;
 const progress=$("pap-progress");progress.replaceChildren();
 if(r){const pr=r.progress;progress.append(el("strong",label(r.status)+" · "+(pr.phase||"")+" · "+oosNum(pr.done||0)+"/"+oosNum(pr.total)+" روز"),el("p",pr.next_at?"تلاش/دریافت بعدی: "+oosDate(pr.next_at):pr.next_day?"روز بعد: "+oosDate(pr.next_day):""));const bar=el("progress","");bar.value=pr.done||0;bar.max=pr.total||1;progress.append(bar);if(r.error)progress.append(el("p",r.error,"notice"));}
 $("pap-results").hidden=!r;$("pap-provisional").hidden=!!out;$("pap-exports").hidden=!out;
 if(r&&papRun!==r.id){papRun=r.id;papOffset=0;papRendered=null;}
 if(out)for(const f of ["json","csv"])$("pap-"+f).href=base+papPath(job,r.id+"/export?format="+f);
 const key=r?.id+":"+r?.progress?.done+":"+r?.status+":"+out?.id;
 if(r&&key!==papRendered){papRendered=key;papResult(job,r.id);}
 clearTimeout(papPoll);if(r?.status==="running")papPoll=setTimeout(()=>papRefresh(job).catch(e=>{if(current?.job.id===job){papMsg(e.message);papRender(current.stages[8]);}}),2000);
}
async function papRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function papAction(action){
 if(papBusy||!current)return;const job=current.job.id,r=current.stages[8].runs[0],body=action==="start"?r?.parameters||papConfig():{action};
 if(action==="stop"&&!window.confirm("توقف نهایی؟ فقط روزهای ثبت‌شده در گزارش می‌آیند؛ نتیجه رد شده و قابل ادامه نیست."))return;
 papBusy=true;papRender(current.stages[8]);
 try{const response=await api(papPath(job,action==="start"?"start":r.id+"/action"),body);if(current?.job.id!==job)return;papMsg(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان برنامه و نتیجه محفوظ است.":"درخواست ثبت شد.");await papRefresh(job);}
 catch(e){if(current?.job.id===job)papMsg(e.message);}finally{papBusy=false;if(current&&activeStage==="forward_paper")papRender(current.stages[8]);}
}
async function papResult(job,run){
 const seq=++papResultSeq;
 try{const d=await api(papPath(job,run+"/result"));if(seq!==papResultSeq||papJob!==job||papRun!==run)return;
 const p=d.package,v=p?.payload,m=d.metrics,s=d.state,mode=current.stages[8].runs[0].parameters.mode;
 $("pap-summary").replaceChildren(el("h3",p?(p.decision==="passed"?"برنامه کامل و معیارها پذیرفته شد":"برنامه پایان یافت؛ "+label(p.decision))+" · آماده Final Report":"در حال پایش برنامه"),el("p",papMode(mode)+" · Simulation only"),el("p",p?.payload.failure_reasons.map(k=>fvReasons[k]||k).join(" · ")||""));
 const metrics=$("pap-metrics");metrics.replaceChildren();robTableWrap(metrics,["Metric","Paper","Holdout"],Object.entries(m).map(([k,x])=>[k,x,v?.holdout_metrics?.[k]??current.stages[8].incoming[0]?.payload.holdout_metrics?.[k]]));
 const curve=$("pap-curve");curve.replaceChildren();if(d.equity_curve.length>1)oosCurve(curve,d.equity_curve,"Paper Equity · UTC day checkpoint");
 const pos=$("pap-position");pos.replaceChildren(el("p","موجودی تحقق‌یافته $"+oosNum(m.realized_balance)+" · Equity $"+oosNum(m.final_equity)+" · معاملات "+d.trade_count+" · سیگنال "+d.signal_count+" · سفارش‌ها "+d.order_count),el("p","کندل آخر: "+(s.last?oosDate(s.last.time):"—")+" · شکاف "+s.gaps+" · دقایق مفقود "+s.absent_minutes));
 const det=el("details","");det.append(el("summary",s.position?"پوزیشن باز شبیه‌سازی‌شده":"بدون پوزیشن باز"),el("pre",JSON.stringify({position:s.position,pending:s.pending},null,2),"meta"));pos.append(det);
 const receipts=$("pap-receipts");receipts.replaceChildren();robTableWrap(receipts,["UTC day","Received UTC","Source","Bars","SHA256"],d.receipts.map(x=>[oosDate(x.day).slice(0,10),oosDate(x.received_at),x.origin,x.snapshot.count,x.snapshot.sha256.slice(0,12)]));
 const q=$("pap-quality");q.replaceChildren();if(v){q.append(el("p","کیفیت: "+label(v.quality.decision)+" · "+v.quality.count+" کندل · "+oosNum(v.quality.weekday_coverage_pct)+"% پوشش"));robTableWrap(q,["UTC day","Bars","Expected","Coverage %","Max gap min","Quality"],v.quality.daily.map(x=>[x.date,x.count,x.expected_minutes,x.coverage_pct,x.largest_missing_minutes,x.status]));}
 papLedger();
 }catch(e){if(seq===papResultSeq){papMsg(e.message);papRendered=null;}}
}
async function papLedger(){
 const seq=++papSeq,job=papJob,run=papRun,kind=$("pap-ledger-kind").value;if(!run)return;
 try{const d=await api(papPath(job,run+"/ledger/"+kind+"?limit=50&offset="+papOffset));if(seq!==papSeq||papJob!==job||papRun!==run)return;
 const table=$("pap-table");table.replaceChildren();const h=el("tr","");["Time UTC","Side / direction","Status","Lots","Entry","SL","TP","Exit","P&L $","Details"].forEach(x=>h.append(el("th",x)));table.append(h);
 for(const t of d.rows){const tr=el("tr","");[oosDate(t.entry_time??t.created_at??t.confirmed_at),t.side??t.direction,t.status??(t.accepted?"Accepted":"Blocked"),t.lots,t.entry_price??t.requested_price,t.sl,t.tp,t.exit_price,t.net_profit].forEach(x=>tr.append(el("td",oosNum(x))));const td=el("td",""),b=el("button","View");b.onclick=()=>$("pap-detail").replaceChildren(el("pre",JSON.stringify(t,null,2),"meta"));td.append(b);tr.append(td);table.append(tr);}
 $("pap-page").textContent=(d.count?papOffset+1:0)+"–"+Math.min(papOffset+50,d.count)+" / "+d.count;$("pap-prev").disabled=papOffset===0;$("pap-next").disabled=papOffset+50>=d.count;
 }catch(e){if(seq===papSeq)papMsg(e.message);}
}
$("pap-form").onsubmit=e=>{e.preventDefault();papAction("start");};for(const a of ["pause","resume","stop"])$("pap-"+a).onclick=()=>papAction(a);
$("pap-reset").onclick=()=>papFill(papPreview.defaults);
$("pap-mode").onchange=()=>{const d=papPreview;if(!d)return;const mode=$("pap-mode").value;$("pap-start").value=mode==="prospective"?d.prospective_start:d.earliest;$("pap-end_exclusive").value=mode==="prospective"?new Date(Date.parse(d.prospective_start)+30*86400000).toISOString().slice(0,10):d.replay_end;papModeNote();};
$("pap-upload").onclick=async()=>{const job=papJob,file=$("pap-csv-file").files[0];if(!file)return papMsg("فایل CSV را انتخاب کنید.");try{const r=await fetch(base+papPath(job,"upload"),{method:"POST",body:file,headers:{"Content-Type":"text/csv"}});const d=await r.json();if(!r.ok)throw Error(d.detail||"Upload failed");if(papJob===job){papCsv=d.sha256;$("pap-csv-info").textContent=d.count+" bars · SHA256: "+d.sha256;}}catch(e){papMsg(e.message);}};
$("pap-ledger-kind").onchange=()=>{papOffset=0;papLedger();};$("pap-prev").onclick=()=>{papOffset=Math.max(0,papOffset-50);papLedger();};$("pap-next").onclick=()=>{papOffset+=50;papLedger();};$("pap-print").onclick=()=>window.print();
