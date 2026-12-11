"use strict";
let fvJob=null,fvRun=null,fvPreview=null,fvBusy=false,fvPoll=null,fvOffset=0,fvSeq=0,fvResultSeq=0,fvRendered=null;
const fvPath=(job,tail)=>"jobs/"+encodeURIComponent(job)+"/final-validation/"+tail;
const fvMsg=v=>$("fv-message").textContent=v;
const fvKeys=["min_trades","min_pf","max_drawdown_pct","min_retention_pct"],fvChecks=["allow_lossless","confirm_unseen"];
const fvStatuses={available:"داده رزروشده آماده آزمون است؛ قیمت‌ها هنوز بررسی نشده‌اند.",locked_to_this_job:"Holdout به همین Job و درخواست اولیه قفل شده است.",holdout_not_reserved:"هیچ Holdout مستقلی رزرو نشده است. در Historical Data یک Job جدید با بازه مستقل و دست‌نخورده رزرو کنید؛ این Job قابل تأیید نهایی نیست.",holdout_exceeds_93_days:"بازه Holdout از سقف ۹۳ روز موتور بیشتر است؛ Job جدید با بازه مستقل و پشتیبانی‌شده بسازید.",holdout_previously_claimed:"این بازه/داده قبلاً در این حساب برای آزمون نهایی مصرف شده است. بازه مستقل جدید لازم است.",holdout_overlaps_prior_research:"این بازه با داده پژوهشی قبلی همین حساب هم‌پوشانی دارد. بازه مستقل جدید لازم است."};
fvStatuses.holdout_overlaps_prior_paper="بازه با Paper قبلی همین حساب هم‌پوشانی دارد." ;
const fvReasons={...oosReasons,retention:"حفظ بازده روزانه کمتر از حداقل",minimum_weekdays:"روز کاری ناکافی",minimum_candles:"کندل ناکافی",minimum_contiguous_windows:"پنجره پیوسته ناکافی",weekday_coverage_or_gap:"پوشش روزانه یا شکاف نامعتبر",execution_cost_exceeds_price:"هزینه از قیمت قابل اجرا بیشتر است"};
function renderFinalPackage(card,p){card.append(el("p","نامزد ثابت #"+p.nominated_id+" · Holdout: "+p.holdout.start+" → "+p.holdout.end_exclusive+" UTC"),el("p","وضعیت Holdout: "+p.holdout_status+" · "+(p.holdout_metrics?"سود خالص $"+oosNum(p.holdout_metrics.net_profit):"بدون اجرای معامله")),el("p","Snapshot SHA256: "+p.holdout.sha256,"meta"),el("p","Artifact SHA256: "+p.artifact.sha256,"meta"));}
function fvFill(c){for(const k of fvKeys)$("fv-"+k).value=c[k];for(const k of fvChecks)$("fv-"+k).checked=c[k];}
function fvConfig(){return Object.fromEntries([...fvKeys.map(k=>[k,Number($("fv-"+k).value)]),...fvChecks.map(k=>[k,$("fv-"+k).checked])]);}
function fvRender(stage){
 const job=current.job.id,p=stage.incoming[0]?.payload,r=stage.runs[0],out=stage.outgoing.find(x=>x.run_id===r?.id);
 if(fvJob!==job){fvJob=job;fvRun=null;fvPreview=null;fvRendered=null;fvOffset=0;++fvSeq;++fvResultSeq;
 for(const id of ["fv-metrics","fv-curve","fv-quality","fv-trades","fv-trade-detail","fv-summary"])$(id).replaceChildren();fvMsg("");
 if(p)api(fvPath(job,"preview")).then(d=>{if(current?.job.id!==job||fvJob!==job)return;fvPreview=d;fvFill(current.stages[7].runs[0]?.parameters||d.defaults);fvRender(current.stages[7]);}).catch(e=>{if(current?.job.id===job)fvMsg(e.message);});
 }
 const d=fvPreview,c=d?.config;
 $("fv-info").textContent=!p?"ابتدا بسته تأییدشده Robustness را ارسال کنید.":r?"نامزد #"+p.nominated_id+" · Holdout و معیارها به این Job قفل شده‌اند.":d?fvStatuses[d.holdout_status]:"بررسی مشخصات داده رزروشده…";
 const config=$("fv-config");config.replaceChildren();
 if(d){config.append(el("p","نامزد #"+d.nominated_id+" · "+d.dataset.symbol+" · "+d.dataset.source+" · M1 · "+d.dataset.price_side),el("p","Training: "+oosDate(d.training.start_utc)+" → "+oosDate(d.training.end_exclusive_utc)),el("p","OOS: "+oosDate(d.oos.start_utc)+" → "+oosDate(d.oos.end_exclusive_utc)),el("p",d.holdout?"Holdout: "+d.holdout.start+" → "+d.holdout.end_exclusive+" UTC · "+oosNum(d.holdout.count)+" M1":"Holdout: —"),el("p","سرمایه مستقل $"+oosNum(c.capital)+" · Spread "+c.spread+" · Slippage "+c.slippage+" · Commission/side $"+c.commission),
 el("p","روش حجم: "+d.parameters.sizing_mode+" · Risk %: "+oosNum(d.parameters.risk_percent)+" · RR: "+d.parameters.rr+" · Range: "+d.parameters.range_bars+" · SL buffer ticks: "+c.sl_buffer_ticks),
 el("p","کنترل کیفیت همان مرحله ۴؛ حداقل "+d.quality_settings.min_weekdays+" روز کاری، "+d.quality_settings.min_candles+" کندل، پوشش روزانه "+d.quality_settings.min_daily_coverage_pct+"%، حداکثر شکاف "+d.quality_settings.max_daily_gap_minutes+" دقیقه."),
 el("p","قفل بازه در رجیستری محلی همین حساب است؛ اطلاع از استفاده خارج از HPR ممکن نیست. Holdout قدیمی آزمون پیش‌رونده محسوب نمی‌شود.","notice"));
 const det=el("details","");det.append(el("summary","پارامترهای کامل نامزد و محیط اجرا (فقط خواندنی)"),el("pre",JSON.stringify({parameters:d.parameters,config:c,quality:d.quality_settings,holdout:d.holdout},null,2),"meta"));config.append(det);
 if(!r&&d.holdout_status!=="available"){const a=el("a","رفتن به Historical Data و ایجاد پژوهش جدید");a.href=link("historical_data","");config.append(a);}
 }
 $("fv-form").hidden=!d||(!r&&d.holdout_status!=="available");
 for(const k of [...fvKeys,...fvChecks])$("fv-"+k).disabled=!!r;
 if(r&&d)fvFill(r.parameters);
 $("fv-reset").disabled=!!r||!d;$("fv-start").disabled=fvBusy||!d||stage.status==="sent"||r?.status==="running";
 $("fv-start").textContent=r?"بررسی درخواست ثبت‌شده (بدون اجرای دوباره)":"اجرای یک‌باره Final Validation";
 $("fv-pause").disabled=fvBusy||r?.status!=="running";$("fv-resume").disabled=fvBusy||!["paused","failed","stopped"].includes(r?.status)||stage.status==="sent";$("fv-stop").disabled=fvBusy||!["running","paused","failed"].includes(r?.status);
 const progress=$("fv-progress");progress.replaceChildren();
 if(r){const pr=r.progress;progress.append(el("strong",label(r.status)+" · "+(pr.phase||"")+" · "+oosNum(pr.done||0)+"/1"),el("p","Elapsed "+oosNum(pr.elapsed_seconds)+" s"));const bar=el("progress","");bar.value=pr.done||0;bar.max=1;progress.append(bar);if(r.error)progress.append(el("p",r.error,"notice"));}
 $("fv-results").hidden=!out;
 if(out){for(const f of ["json","csv"])$("fv-"+f).href=base+fvPath(job,r.id+"/export?format="+f);if(fvRendered!==out.id){fvRendered=out.id;fvRun=r.id;fvOffset=0;fvResult(job,r.id);}}
 clearTimeout(fvPoll);if(r?.status==="running")fvPoll=setTimeout(()=>fvRefresh(job).catch(e=>{if(current?.job.id===job){fvMsg(e.message);fvRender(current.stages[7]);}}),1200);
}
async function fvRefresh(job){if(current?.job.id!==job)return;const d=await api("jobs/"+job);if(current?.job.id===job){current=d;render();}}
async function fvAction(action){
 if(fvBusy||!current)return;const job=current.job.id,r=current.stages[7].runs[0],body=action==="start"?r?.parameters||fvConfig():{action};
 fvBusy=true;fvRender(current.stages[7]);
 try{const response=await api(fvPath(job,action==="start"?"start":r.id+"/action"),body);if(current?.job.id!==job)return;fvMsg(response.duplicate?"این درخواست قبلاً ثبت شده است؛ همان آزمون و نتیجه محفوظ است.":"درخواست ثبت شد. بازه Holdout مصرف و قفل شد.");await fvRefresh(job);}
 catch(e){if(current?.job.id===job)fvMsg(e.message);}finally{fvBusy=false;if(current&&activeStage==="final_validation")fvRender(current.stages[7]);}
}
async function fvResult(job,run){
 const seq=++fvResultSeq;
 try{const d=await api(fvPath(job,run+"/result"));if(seq!==fvResultSeq||fvJob!==job||fvRun!==run)return;
 const p=d.package,v=p.payload,m=v.holdout_metrics,t=v.thresholds;
 const summary=$("fv-summary");summary.replaceChildren(el("h3",p.decision==="passed"?"آزمون نهایی پذیرفته شد · آماده ارسال به Forward / Paper":p.decision==="insufficient_data"?"داده ناکافی · بدون اجرای موتور · آماده Final Report":"آزمون نهایی رد شد · آماده Final Report"),el("p","Scenario #"+v.nominated_id+" · "+(v.failure_reasons.length?v.failure_reasons.map(k=>fvReasons[k]||k).join(" · "):"همه معیارها پذیرفته شد")),el("p","هیچ اجرای واقعی سفارش یا تضمین سود آینده وجود ندارد.","notice"));
 const host=$("fv-metrics");host.replaceChildren();
 const days=(v.oos.end_exclusive_utc-v.oos.start_utc)/86400,trainDays=(v.training.end_exclusive_utc-v.training.start_utc)/86400,holdDays=v.holdout.total_days,cap=v.holdout_config.capital,tm=v.training_metrics,om=v.oos_metrics;
 robTableWrap(host,["Metric","Training","OOS","Holdout"],[["Return/day %",tm.net_profit/cap*100/trainDays,om.net_profit/cap*100/days,m?m.net_profit/cap*100/holdDays:null],...Object.keys(tm).map(k=>[k,tm[k],om[k],m?.[k]])]);
 const curve=$("fv-curve");curve.replaceChildren();if(d.equity_curve.length)oosCurve(curve,d.equity_curve,"Holdout Equity · daily close (independent capital)");
 const q=$("fv-quality");q.replaceChildren(el("p","کیفیت: "+label(v.quality.decision)+" · پوشش روز کاری "+oosNum(v.quality.weekday_coverage_pct)+"% · "+v.quality.count+" کندل · "+v.quality.internal_gaps+" شکاف"));
 robTableWrap(q,["Gate","Required","Actual","Decision"],[
 ["Net profit $","> 0",m?.net_profit,m?robPass(m.net_profit>0):"Not tested"],["Trades",t.min_trades,m?.trades,m?robPass(m.trades>=t.min_trades):"Not tested"],["Profit Factor",t.min_pf,m?.profit_factor,m?robPass(!v.failure_reasons.includes("pf")&&!v.failure_reasons.includes("pf_undefined")):"Not tested"],["Drawdown %",t.max_drawdown_pct,m?.max_drawdown_pct,m?robPass(m.max_drawdown_pct<=t.max_drawdown_pct):"Not tested"],["Return retention %",t.min_retention_pct,v.comparison?.return_retention_pct,m?robPass(!v.failure_reasons.includes("retention")):"Not tested"]]);
 robTableWrap(q,["UTC day","Bars","Expected","Coverage %","Max gap min","Quality"],v.quality.daily.map(x=>[x.date,x.count,x.expected_minutes,x.coverage_pct,x.largest_missing_minutes,x.status]));
 fvTrades();
 }catch(e){if(seq===fvResultSeq){fvMsg(e.message);fvRendered=null;}}
}
async function fvTrades(){
 const seq=++fvSeq,job=fvJob,run=fvRun;if(!run)return;
 try{const d=await api(fvPath(job,run+"/trades?limit=50&offset="+fvOffset));if(seq!==fvSeq||fvJob!==job||fvRun!==run)return;
 const table=$("fv-trades");table.replaceChildren();const h=el("tr","");["Entry UTC","Exit UTC","Side","Lots","Qty","Entry","SL","TP","Exit","P&L $","Reason","Details"].forEach(x=>h.append(el("th",x)));table.append(h);
 for(const t of d.rows){const tr=el("tr","");[oosDate(t.entry_time),oosDate(t.exit_time),t.side,t.lots,t.quantity,t.entry_price,t.sl,t.tp,t.exit_price,t.net_profit,t.reason].forEach(x=>tr.append(el("td",oosNum(x))));const td=el("td",""),b=el("button","View");b.onclick=()=>$("fv-trade-detail").replaceChildren(el("pre",JSON.stringify(t,null,2),"meta"));td.append(b);tr.append(td);table.append(tr);}
 $("fv-page").textContent=(d.count?fvOffset+1:0)+"–"+Math.min(fvOffset+50,d.count)+" / "+d.count;$("fv-prev").disabled=fvOffset===0;$("fv-next").disabled=fvOffset+50>=d.count;
 }catch(e){if(seq===fvSeq)fvMsg(e.message);}
}
$("fv-form").onsubmit=e=>{e.preventDefault();fvAction("start");};for(const a of ["pause","resume","stop"])$("fv-"+a).onclick=()=>fvAction(a);
$("fv-reset").onclick=()=>fvFill(fvPreview.defaults);
$("fv-prev").onclick=()=>{fvOffset=Math.max(0,fvOffset-50);fvTrades();};$("fv-next").onclick=()=>{fvOffset+=50;fvTrades();};$("fv-print").onclick=()=>window.print();
