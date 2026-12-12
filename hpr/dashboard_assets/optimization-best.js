"use strict";
(()=>{
let current=null,ranking=null,final=null,advancedChoice=null;
const el=(tag,text)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;return node;};
const label={overall:"Best Overall",profit:"Best Profit",low_drawdown:"Best Low Drawdown",stability:"Best Stability",oos:"Best Out-of-Sample"};
const params=p=>[p.range_bars+" bars",p.max_range_pips+" max pip",p.breakout_pips+" breakout pip",Math.round(p.body_ratio*100)+"% body","RR "+p.rr,p.sizing_mode||"fixed_volume",p.risk_percent==null?"":p.risk_percent+"% risk"].filter(Boolean).join(" · ");
const metric=m=>m?"Net $"+fmt(m.net_profit)+" · DD "+fmt(m.max_drawdown_pct)+"% · PF "+(m.profit_factor==null?(m.net_profit>0?"∞":"—"):fmt(m.profit_factor))+" · Trades "+m.trades:" OOS اجرا نشده";
function card(parent,title,lines){const a=el("section");a.style.cssText="border:1px solid #64748b;border-radius:8px;padding:12px";a.append(el("h3",title));for(const line of lines)a.append(el("p",line));parent.append(a);return a;}
function filters(){
 return {min_trades:Number($("rankMinTrades").value),min_pf:Number($("rankMinPF").value),max_drawdown_pct:Number($("rankMaxDD").value),require_oos:$("rankRequireOOS").checked,min_oos_trades:Number($("rankMinOOS").value)};
}
function status(s){$("rankStatus").textContent=s;}
function viewRanking(){
 advancedChoice=null;
 const r=ranking;
 status(r.eligible+" / "+r.total+" واجد شرایط · رد شده: "+Object.entries(r.rejected).map(([k,v])=>k+"="+v).join(" · "));
 $("rankWeights").textContent="وزن مؤثر: "+Object.entries(r.weights).map(([k,v])=>k+" "+(100*v/Object.values(r.weights).reduce((a,b)=>a+b,0)).toFixed(1)+"%").join(" · ")+(r.omitted.length?" · حذف به علت نبود داده یا انتخاب کاربر: "+r.omitted.join(", "):"")+" · Stability: R² روند صعودی سرمایه پس از معاملات بسته‌شده؛ نه نوسان لحظه‌ای.";
 $("winnerCards").replaceChildren();$("rankTable").replaceChildren();$("finalScenario").replaceChildren();
 const byId=new Map(r.rows.map(x=>[x.id,x]));
 for(const [k,v] of Object.entries(r.winners)){
   const row=byId.get(v);const a=card($("winnerCards"),label[k],row?["#"+v+" · Score "+fmt(row.score),params(row.parameters),"Training: "+metric(row.metrics),"OOS: "+metric(row.oos)]:["داده یا ترکیب واجد شرایط موجود نیست"]);
   if(row){const b=el("button","انتخاب برای آزمون نهایی");b.type="button";b.onclick=()=>{$("finalScenario").value=v;$("finalStart").focus();};a.append(b);}
 }
 const table=$("rankTable"),head=el("thead"),h=el("tr");
 for(const v of ["Rank","ID","Score /100","Parameters","Training net $","DD %","PF","Trades","Stability","OOS net $","OOS trades","Components"])h.append(el("th",v));head.append(h);table.append(head);
 const body=el("tbody");
 r.rows.slice(0,100).forEach((row,i)=>{const tr=el("tr");for(const v of [i+1,row.id,fmt(row.score),params(row.parameters),fmt(row.metrics.net_profit),fmt(row.metrics.max_drawdown_pct),row.metrics.profit_factor==null?"∞":fmt(row.metrics.profit_factor),row.metrics.trades,fmt(row.metrics.equity_stability),fmt(row.oos?.net_profit),row.oos?.trades??"—",Object.entries(row.components).map(([k,v])=>k+":"+fmt(v)).join(" · ")])tr.append(el("td",v));body.append(tr);});
 table.append(body);
 for(const row of r.rows){const option=el("option","#"+row.id+" · "+fmt(row.score)+" · "+params(row.parameters));option.value=row.id;$("finalScenario").append(option);}
 $("rankExport").disabled=false;$("finalRun").disabled=!!final||!r.eligible;
 if(!r.eligible)status($("rankStatus").textContent+" · هیچ برنده‌ای وجود ندارد؛ فیلترها یا تعداد OOS را بررسی کنید.");
}
function plot(points){
 $("finalPlot").replaceChildren();if(!points.length)return;
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 900 250");
 const ys=points.map(p=>p.equity),lo=Math.min(...ys),hi=Math.max(...ys),first=points[0].time,last=points.at(-1).time;
 const x=p=>70+780*(p.time-first)/Math.max(1,last-first),y=p=>210-180*(p.equity-lo)/Math.max(.00001,hi-lo);
 const node=(tag,attrs,text)=>{const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text)n.textContent=text;svg.append(n);};
 for(let i=0;i<5;i++){const value=lo+(hi-lo)*i/4,yy=210-180*i/4;node("line",{x1:70,x2:850,y1:yy,y2:yy,stroke:"#64748b","stroke-opacity":.4});node("text",{x:65,y:yy+4,fill:"currentColor","text-anchor":"end","font-size":11},fmt(value));}
 node("polyline",{points:points.map(p=>x(p)+","+y(p)).join(" "),fill:"none",stroke:"#22c55e","stroke-width":2});
 node("text",{x:70,y:240,fill:"currentColor","font-size":12},dates(first));node("text",{x:850,y:240,fill:"currentColor","text-anchor":"end","font-size":12},dates(last));$("finalPlot").append(svg);
}
function showFinal(){
 $("finalSummary").replaceChildren();$("finalRun").disabled=!!final||(!ranking?.eligible&&!advancedChoice);$("finalExport").disabled=!final;
 $("finalHandoff").hidden=!final;
 $("finalNext").href=stageLink("reports");
 if(!final){$("finalStatus").textContent="هنوز آزمون نهایی اجرا نشده است.";return;}
 $("finalStatus").textContent="قفل شده · Scenario #"+final.scenario+" · "+dates(final.start)+" تا "+dates(final.end)+" · هیچ انتخاب مجددی برای این Job مجاز نیست.";
 card($("finalSummary"),"Training", [metric(final.selection_training)]);
 card($("finalSummary"),"OOS / Selection",[metric(final.selection_oos)]);
 card($("finalSummary"),"Final Holdout",[metric(final.result.metrics),params(final.parameters),"Candles "+final.data.count+" · Gaps "+final.data.gaps,"Actual "+stamp(final.data.first)+" → "+stamp(final.data.last),"SHA256 "+final.data.sha256]);
 plot(final.result.equity_curve);
}
window.resetBestScenario=()=>{current=null;ranking=null;final=null;advancedChoice=null;$("rankStatus").textContent="";$("rankWeights").textContent="";for(const id of ["winnerCards","rankTable","finalScenario","finalSummary","finalPlot"])$(id).replaceChildren();$("finalRun").disabled=true;$("rankExport").disabled=true;$("finalExport").disabled=true;};
window.loadBestScenario=async report=>{
 current=report;const start=report.job.config.end+60;$("finalStart").value=dates(start);
 const end=new Date(start*1000);end.setUTCMonth(end.getUTCMonth()+1);end.setUTCDate(end.getUTCDate()-1);$("finalEnd").value=end.toISOString().slice(0,10);
 $("rankRun").disabled=report.job.status!=="finished";
 $("rankRequireOOS").checked=report.job.config.validation_start!=null;
 final=await api("/"+report.job.id+"/final");showFinal();
 status(report.job.status==="finished"?"فیلترها را تعیین و استخراج را اجرا کنید.":"ابتدا همه تست‌ها را کامل کنید.");
};
window.loadFinalHandoff=async ()=>{
 if(final) return;
 const run=await api("/"+job.id+"/advanced"+(stageQuery.get("run")?"/"+encodeURIComponent(stageQuery.get("run")):"/latest-finished"));
 if(run.status!=="finished"||!run.report?.selected.length) throw Error("نتیجهٔ آمادهٔ Advanced OOS در دسترس نیست.");
 const select=$("finalScenario"), costs=$("finalCosts"), sid=Number(stageQuery.get("scenario"));
 for(const id of run.report.selected) select.add(new Option("#"+id,id));
 if(run.report.selected.includes(sid)) select.value=sid;
 function updateChoice(){
   advancedChoice={advanced_run:run.id,costs:JSON.parse(costs.value)};
   $("finalRun").disabled=false;
 }
 function fillEnvironments(){
   costs.replaceChildren();
   for(const row of run.report.results){
     if(row.id===Number(select.value)) costs.add(new Option(row.costs.join(" / "),JSON.stringify(row.costs)));
   }
   if([...costs.options].some(option=>option.value===stageQuery.get("costs"))) costs.value=stageQuery.get("costs");
   updateChoice();
 }
 select.onchange=fillEnvironments;
 costs.onchange=updateChoice;
 fillEnvironments();
 $("finalStatus").textContent="سناریو و هزینهٔ OOS آماده‌اند. بازهٔ مستقل را انتخاب کنید.";
};
$("rankRun").onclick=()=>wrap(async()=>{try{ranking=await api("/"+current.job.id+"/ranking",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(filters())});viewRanking();}catch(e){status(e.message);}});
for(const id of ["rankMinTrades","rankMinPF","rankMaxDD","rankRequireOOS","rankMinOOS"])$(id).onchange=()=>{ranking=null;$("finalRun").disabled=true;$("rankExport").disabled=true;status("فیلترها تغییر کرده‌اند؛ استخراج را دوباره اجرا کنید.");};
$("rankExport").onclick=()=>download("HPR-ranking-"+current.job.id+".json",JSON.stringify(ranking,null,2),"application/json");
$("finalRun").onclick=()=>wrap(async()=>{try{
 const scenario=Number($("finalScenario").value),start=Date.parse($("finalStart").value+"T00:00:00Z")/1000,end=Date.parse($("finalEnd").value+"T00:00:00Z")/1000+86340;
 if((!ranking&&!advancedChoice)||!scenario||!Number.isFinite(start)||!Number.isFinite(end))throw Error("ترکیب و تاریخ‌ها را انتخاب کنید.");
 if(!window.confirm("ترکیب #"+scenario+" و بازه نهایی قفل می‌شوند. ادامه؟"))return;
 $("finalStatus").textContent="در حال اجرای آزمون مستقل...";
 final=await api("/"+current.job.id+"/final",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({scenario,start,end,...(advancedChoice||{filters:ranking.filters})})});showFinal();
 }catch(e){$("finalStatus").textContent=e.message;}});
$("finalExport").onclick=()=>download("HPR-final-"+current.job.id+".json",JSON.stringify(final,null,2),"application/json");
})();
