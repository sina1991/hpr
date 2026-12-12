"use strict";
// Report data comes only from the selected, account-scoped persisted job.
(() => {
const colors=["#38bdf8","#34d399","#f59e0b","#c084fc","#f472b6"];
const sizing=p=>(p.sizing_mode||"fixed_volume")+(p.risk_percent!=null?" · "+p.risk_percent+"%":"");
const fields={range_bars:"Range candles",max_range_pips:"Max range pip",breakout_pips:"Breakout pip",body_ratio:"Body %",rr:"R:R"};
let report=null, tradeDetail=null, candlePage=null, chartCenter=null;
const el=(tag,text)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;return n;};
const value=(k,v)=>k==="body_ratio"?Math.round(v*10000)/100:v;
const money=x=>fmt(x);
const time=x=>"\u2066"+stamp(x).replace("T"," ").replace(".000Z"," UTC")+"\u2069";
const clear=id=>$(id).replaceChildren();
function cells(table,headers,rows,callback){
  table.replaceChildren();const head=el("thead"),tr=el("tr");
  for(const h of headers)tr.append(el("th",h));head.append(tr);table.append(head);
  const body=el("tbody");
  rows.forEach((row,i)=>{const r=el("tr");for(const v of row)r.append(el("td",v));if(callback)callback(r,i);body.append(r);});table.append(body);
}
function options(control,entries){control.replaceChildren();for(const [v,label] of entries){const o=el("option",label);o.value=v;control.append(o);}}
function hint(message){$("reportHint").textContent=message;}
function block(title,lines){const a=el("article");a.append(el("h3",title));for(const line of lines){const p=el("p",line);p.dir="auto";if(line.startsWith("SHA256"))p.className="hash";a.append(p);}$("reportSummary").append(a);}
function stats(m){return [m.trades,money(m.net_profit),money(m.win_rate),money(m.profit_factor),money(m.max_drawdown),money(m.max_drawdown_pct),m.ambiguous_exits,m.end_of_data_exits];}
function coverage(d,start,end){
  const outside=(d.first-start+end-d.last)/60;
  return [d.count+" کندل M1",time(d.first)+" → "+time(d.last),"شکاف‌های داخلی: "+d.gaps+" · دقایق بدون کندل: "+d.absent_minutes,
    "دقایق در ابتدا/انتهای بازه بدون کندل: "+outside,"SHA256: "+d.sha256];
}
function summary(){
  clear("reportSummary");const j=report.job,c=j.config,d=j.data,rs=report.training,vs=report.validation;
  const profitable=rs.filter(r=>r.metrics.net_profit>0).length;
  block("شناسه و وضعیت",["Job: "+j.id,"Engine version: "+j.version,j.status+" · "+j.done+"/"+j.total+" training","ترکیب سودآور: "+profitable+"/"+rs.length,
    "ترکیب بدون معامله: "+rs.filter(r=>r.metrics.trades===0).length,
    "بازه درخواستی: "+time(c.start)+" → "+time(c.end)]);
  block("کیفیت داده",[d.symbol+" · "+d.source+" · "+d.period,...coverage(d,c.start,c.end),"شکاف‌ها شامل تعطیلی بازار نیز هستند؛ به‌تنهایی نشانه خطای داده نیستند."]);
  block("محیط اجرا",["Capital: $"+c.capital+" · Fixed Quantity: "+c.quantity,"Sizing: "+(c.sizing_modes||["fixed_volume"]).join(", ")+" · Risk %: "+(c.risk_percent||[1]).join(", "),"Contract / step / min / max: "+[c.contract_size??100,c.lot_step??.01,c.min_lot??.01,c.max_lot??100].join(" / "),"Pip: "+c.pip_size+" · Tick: "+c.tick_size+" · Buffer: "+c.sl_buffer_ticks,
    "Spread: "+c.spread+" · Slippage: "+c.slippage+" · Commission/side: $"+c.commission,"SL Based · یک معامله · بدون Swap/Margin","SL مقدم بر TP در برخورد مبهم M1. Drawdown بر مبنای Close؛ قیمت Ask واقعی نداریم."]);
  if(c.validation_start!=null){
    block("آموزش",["تا "+time(c.validation_start-60),...coverage(d.training,c.start,c.validation_start-60)]);
    block("اعتبارسنجی",["از "+time(c.validation_start),...coverage(d.validation,c.validation_start,c.end),"Top "+c.validation_top+" · Min training trades "+c.validation_min_trades,
      "انتخاب با Net profit آموزش؛ هیچ بهینه‌سازی روی اعتبارسنجی انجام نشده."]);
  }
  block("ملاحظات",["نتایج شبیه‌سازی تاریخی هستند، نه پیش‌بینی آینده.","هزینه صفر عملکرد واقعی بروکر را نشان نمی‌دهد.","نتایج بدون معامله یا تعداد معاملات کم قابل اتکا نیستند.","بستن اجباری در پایان هر بخش جداگانه گزارش می‌شود."]);
  $("validationSummary").textContent=c.validation_start==null?"این آزمایش تقسیم خارج از نمونه ندارد؛ برای OOS یک آزمایش جدید با تقسیم تاریخ اجرا کنید.":j.done!==j.total?"آموزش کامل نشده؛ هنوز انتخاب نهایی معتبر نیست.":`OOS: ${vs.length}/${j.validation_total??0} · ترکیب سودآور در اعتبارسنجی: ${vs.filter(r=>r.validation.metrics.net_profit>0).length}/${vs.length} · رتبه ثابت آموزش`;
  cells($("validationTable"),["Rank","ID","Sizing","Train trades","Train net $","Train win %","Train PF","Train DD $","Train DD %","Train ambig.","Train EOD","OOS trades","OOS net $","OOS win %","OOS PF","OOS DD $","OOS DD %","OOS ambig.","OOS EOD","Detail"],vs.map(r=>[r.rank,r.id,sizing(r.training.parameters),...stats(r.training.metrics),...stats(r.validation.metrics)]),(tr,i)=>{
    const td=el("td"),b=el("button","نمایش");b.type="button";b.onclick=()=>{ window.selectOptimizationResult(vs[i].id,"validation");};td.append(b);tr.append(td);
  });
  const top=rs.filter(r=>r.metrics.trades>0).slice(0,20);
  cells($("topTable"),["ID","Range","Max Pip","Break Pip","Body %","RR","Sizing","Trades","Net $","Win %","PF","DD $","DD %","Ambig.","EOD"],top.map(r=>[r.id,...Object.keys(fields).map(k=>value(k,r.parameters[k])),sizing(r.parameters),...stats(r.metrics)]));
  $("validationCsv").disabled=!vs.length;
  $("chartPhase").options[1].disabled=!vs.length;
  $("chartPhase").value="training";
}
function heatControls(){
  const entries=Object.entries(fields);options($("heatX"),entries);options($("heatY"),entries);
  $("heatX").value="rr";$("heatY").value="range_bars";heatFilters();
}
function heatFilters(){
  const x=$("heatX").value,y=$("heatY").value;
  if(x===y){$("heatY").value=Object.keys(fields).find(k=>k!==x);}
  clear("heatFilters");
  const modeLabel=el("label","Sizing/Risk "),modeSelect=el("select");modeSelect.id="heatSizing";
  const modes=[...new Set(report.training.map(r=>sizing(r.parameters)))];
  options(modeSelect,modes.map(v=>[v,v]));modeSelect.onchange=heat;modeLabel.append(modeSelect);$("heatFilters").append(modeLabel);
  for(const k of Object.keys(fields).filter(k=>k!==$("heatX").value&&k!==$("heatY").value)){
    const label=el("label",fields[k]+" "),s=el("select");s.dataset.field=k;options(s,[["all","همه"],...report.job.config[k].slice().sort((a,b)=>a-b).map(v=>[v,value(k,v)])]);s.onchange=heat;label.append(s);$("heatFilters").append(label);
  }heat();
}
function heat(){
  const x=$("heatX").value,y=$("heatY").value,metric=$("heatMetric").value;
  const filters=Array.from($("heatFilters").querySelectorAll("select")).filter(n=>n.dataset.field&&n.value!=="all");
  const rows=report.training.filter(r=>sizing(r.parameters)===$("heatSizing").value&&filters.every(n=>r.parameters[n.dataset.field]===Number(n.value)));
  const xs=report.job.config[x].slice().sort((a,b)=>a-b),ys=report.job.config[y].slice().sort((a,b)=>a-b);
  const groups=new Map();
  for(const r of rows){const key=r.parameters[x]+":"+r.parameters[y];if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const metricValue=rs=>metric==="positive"?100*rs.filter(r=>r.metrics.net_profit>0).length/rs.length:rs.reduce((sum,r)=>sum+(metric==="drawdown"?r.metrics.max_drawdown:r.metrics.net_profit),0)/rs.length;
  const scale=Math.max(1,...Array.from(groups.values(),rs=>Math.abs(metricValue(rs))));
  const table=$("heatTable");table.replaceChildren();const head=el("tr");head.append(el("th",fields[y]+" / "+fields[x]));for(const v of xs)head.append(el("th",value(x,v)));table.append(head);
  for(const v of ys){const tr=el("tr");tr.append(el("th",value(y,v)));for(const u of xs){
    const td=el("td"),rs=groups.get(u+":"+v);if(!rs){td.textContent="—";}else{
      const m=metricValue(rs),b=el("button",money(m)+(metric==="positive"?"%":"")+" · N="+rs.length);b.type="button";
      const rgb=metric==="drawdown"||m<0?[239,68,68]:m>0?[34,197,94]:[148,163,184];const intensity=.2+.55*Math.abs(m)/scale;b.style.backgroundColor="rgb("+rgb.map(c=>Math.round(255+(c-255)*intensity)).join(",")+")";
      const rank=rs.slice().sort((a,b)=>b.metrics.net_profit-a.metrics.net_profit||a.id-b.id);
      b.title=rank.slice(0,5).map(r=>"#"+r.id+" "+money(r.metrics.net_profit)).join("; ");
      b.onclick=()=>{$("heatDetail").textContent=fields[y]+" "+value(y,v)+" / "+fields[x]+" "+value(x,u)+" · N="+rs.length+" · Top IDs: "+b.title;};td.append(b);
    }tr.append(td);}table.append(tr);}
  $("heatDetail").textContent="ترکیب‌های نمایش داده‌شده: "+rows.length+"/"+report.training.length+" · "+(report.job.status==="finished"?"کامل":"نتایج جزئی");
}
function svg(tag,attrs={},text){const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!=null)n.textContent=text;return n;}
function plot(id,min,max,format){
  clear(id);const w=1000,h=360,l=86,r=96,t=20,b=45;
  if(max<=min){max=min+1;min-=1;}const pad=(max-min)*.08;max+=pad;min-=pad;
  const y=v=>t+(max-v)/(max-min)*(h-t-b),root=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img"});
  for(let i=0;i<6;i++){const v=min+(max-min)*i/5,yy=y(v);root.append(svg("line",{x1:l,x2:w-r,y1:yy,y2:yy,stroke:"#64748b","stroke-opacity":.28}),svg("text",{x:l-6,y:yy+4,"text-anchor":"end",fill:"currentColor","font-size":12},format(v)));}
  $(id).append(root);return {root,y,l,r,t,b,w,h};
}
function ids(){const raw=$("equityIds").value.split(",").map(x=>x.trim());if(raw.some(x=>!/^\d+$/.test(x)))throw Error("شناسه صحیح وارد کنید");const result=[...new Set(raw.map(Number))];if(!result.length||result.length>5||result.some(x=>x<1))throw Error("۱ تا ۵ ترکیب انتخاب کنید");return result;}
function reduced(points){
  if(points.length<=3500)return points;
  const step=Math.ceil(points.length/1500),out=[points[0]];
  for(let i=1;i<points.length-1;i+=step){const batch=points.slice(i,Math.min(i+step,points.length-1));let lo=batch[0],hi=batch[0];for(const p of batch){if(p.equity<lo.equity)lo=p;if(p.equity>hi.equity)hi=p;}out.push(...(lo.time<=hi.time?[lo,hi]:[hi,lo]));}
  out.push(points.at(-1));return out;
}
async function equity(){
  const selected=ids(),phase=$("chartPhase").value;
  const results=[];for(const id of selected)results.push(await api("/"+report.job.id+"/result/"+id+"?phase="+phase));
  const series=results.map(r=>reduced(r.equity_curve));
  let min=Infinity,max=-Infinity,first=Infinity,last=-Infinity;for(const s of series)for(const p of s){min=Math.min(min,p.equity);max=Math.max(max,p.equity);first=Math.min(first,p.time);last=Math.max(last,p.time);}
  const g=plot("equityPlot",min,max,money),x=t=>g.l+(t-first)/Math.max(1,last-first)*(g.w-g.l-g.r);
  for(let i=0;i<5;i++){const t=first+(last-first)*i/4;g.root.append(svg("text",{x:x(t),y:g.h-12,"text-anchor":"middle",fill:"currentColor","font-size":11},(last-first<172800?stamp(t).slice(5,16).replace("T"," "):stamp(t).slice(0,10))));}
  clear("equityLegend");series.forEach((s,i)=>{const path=svg("polyline",{points:s.map(p=>x(p.time).toFixed(2)+","+g.y(p.equity).toFixed(2)).join(" "),fill:"none",stroke:colors[i],"stroke-width":2});path.append(svg("title",{},"#"+selected[i]));g.root.append(path);
    const p=el("p","#"+selected[i]+" · "+sizing(results[i].parameters)+" · "+phase+" · Net $"+money(results[i].metrics.net_profit)+" · DD $"+money(results[i].metrics.max_drawdown)+" · Trades "+results[i].metrics.trades);p.style.color=colors[i];$("equityLegend").append(p);});
}
function exitBar(t){return t.exit_evidence==="m1_range"||t.reason==="end_of_data"?t.exit_time-60:t.exit_time;}
function selectedTrade(){return tradeDetail?.trades[Number($("tradeSelect").value)];}
async function tradeLoad(){
  const id=Number($("tradeScenario").value),phase=$("chartPhase").value;if(!Number.isInteger(id)||id<1)throw Error("Scenario ID نامعتبر");
  const detail=await api("/"+report.job.id+"/result/"+id+"?phase="+phase);tradeDetail={...detail,id,phase};candlePage=null;
  options($("tradeSelect"),detail.trades.map((t,i)=>[i,"#"+(i+1)+" "+(t.direction===1?"Buy":"Sell")+" "+time(t.entry_time)+" "+t.reason]));
  cells($("tradeTable"),["#","Side","Entry UTC","Entry","SL","TP","Exit UTC","Exit","Reason","Units","Lots","Balance at entry","Risk target $","Planned SL loss $","Net $","Evidence"],detail.trades.map((t,i)=>[i+1,t.direction===1?"Buy":"Sell",time(t.entry_time),t.entry_price,t.sl,t.tp,time(t.exit_time),t.exit_price,t.reason,t.quantity,t.lots??"—",money(t.balance_at_entry),money(t.risk_target),money(t.planned_stop_loss),money(t.net_profit),t.exit_evidence+(t.exit_ambiguous?" · ambiguous":"")]),(row,i)=>{
    row.onclick=()=>wrap(async()=>{$("tradeSelect").value=i;await showTrade("entry");});
  });
  if(!detail.trades.length){$("tradeInfo").textContent="معامله‌ای وجود ندارد.";clear("candlePlot");return;}
  await showTrade("entry");
}
async function showTrade(where){
  const t=selectedTrade();if(!t)return;
  $("tradeInfo").textContent="#"+tradeDetail.id+" · "+tradeDetail.phase+" · "+(t.direction===1?"Buy":"Sell")+" · Entry "+t.entry_price+" · SL "+t.sl+" · TP "+t.tp+" · Exit "+t.exit_price+" · "+t.reason+" · Units "+t.quantity+" · Lots "+(t.lots??"—")+" · Target $"+money(t.risk_target)+" · Planned SL $"+money(t.planned_stop_loss)+" · P/L $"+money(t.net_profit)+(t.exit_ambiguous?" · SL/TP ambiguous":"")+" · "+t.exit_evidence;
  Array.from($("tradeTable").querySelectorAll("tbody tr")).forEach((row,i)=>row.dataset.selected=String(i===Number($("tradeSelect").value)));
  chartCenter=where==="exit"?exitBar(t):t.entry_time;
  await candles(chartCenter);
}
async function candles(center){
  if(!tradeDetail||!selectedTrade())return;
  candlePage=await api("/"+report.job.id+"/candles/"+tradeDetail.id+"?phase="+tradeDetail.phase+"&center="+Math.max(0,center)+"&limit=100");
  const bs=candlePage.candles,t=selectedTrade(),first=bs[0].time,last=bs.at(-1).time;
  chartCenter=bs[Math.floor(bs.length/2)].time;
  $("candlePrev").disabled=first===candlePage.first;$("candleNext").disabled=last===candlePage.last;
  let min=Math.min(...bs.map(b=>b.low)),max=Math.max(...bs.map(b=>b.high));
  const overlap=last>=t.range_start&&first<=exitBar(t);
  if(overlap){min=Math.min(min,t.sl,t.tp,t.entry_price,t.exit_price);max=Math.max(max,t.sl,t.tp,t.entry_price,t.exit_price);}
  const g=plot("candlePlot",min,max,x=>x.toFixed(5).replace(/0+$/,"").replace(/\.$/,"")),step=(g.w-g.l-g.r)/bs.length,x=i=>g.l+step*(i+.5);
  const find=stamp=>bs.findIndex(b=>b.time===stamp);
  const range=bs.map((b,i)=>b.time>=t.range_start&&b.time<t.signal_bar_time?i:-1).filter(i=>i>=0);
  if(range.length){const left=x(range[0])-step/2,right=x(range.at(-1))+step/2;g.root.append(svg("rect",{x:left,y:g.y(t.range_high),width:right-left,height:g.y(t.range_low)-g.y(t.range_high),fill:"#64748b","fill-opacity":.28,stroke:"#94a3b8"}));}
  bs.forEach((b,i)=>{const xx=x(i),color=b.close>=b.open?"#16a34a":"#dc2626";g.root.append(svg("line",{x1:xx,x2:xx,y1:g.y(b.high),y2:g.y(b.low),stroke:color}),svg("rect",{x:xx-step*.32,y:Math.min(g.y(b.open),g.y(b.close)),width:step*.64,height:Math.max(1,Math.abs(g.y(b.open)-g.y(b.close))),fill:color}));if(i&&b.time-bs[i-1].time!==60)g.root.append(svg("line",{x1:xx-step/2,x2:xx-step/2,y1:g.t,y2:g.h-g.b,stroke:"#94a3b8","stroke-dasharray":"3 4"}));});
  if(overlap)for(const [label,p,color] of [["SL",t.sl,"#dc2626"],["TP",t.tp,"#16a34a"],["Entry",t.entry_price,"#ca8a04"]]){g.root.append(svg("line",{x1:g.l,x2:g.w-g.r,y1:g.y(p),y2:g.y(p),stroke:color,"stroke-dasharray":"5 4"}),svg("text",{x:g.w-g.r+4,y:g.y(p)+4,fill:color,"font-size":11},label));}
  for(const [label,minute,p,color] of [["Signal",t.signal_bar_time,null,"#60a5fa"],["Entry",t.entry_time,t.entry_price,"#ca8a04"],["Exit "+t.reason,exitBar(t),t.exit_price,"#c084fc"]]){
    const i=find(minute);if(i<0)continue;const yy=p==null?g.y(bs[i].high):g.y(p);g.root.append(svg("line",{x1:x(i),x2:x(i),y1:g.t,y2:g.h-g.b,stroke:color,"stroke-dasharray":"3 4"}),svg("circle",{cx:x(i),cy:yy,r:4,fill:color}),svg("text",{x:x(i),y:label==="Signal"?12:Math.max(15,yy-9),"text-anchor":"middle",fill:color,"font-size":10},label));
  }
  for(let i=0;i<bs.length;i+=Math.max(1,Math.ceil(bs.length/5)))g.root.append(svg("text",{x:x(i),y:g.h-10,"text-anchor":"middle",fill:"currentColor","font-size":10},stamp(bs[i].time).slice(5,16).replace("T"," ")));
  g.root.append(svg("text",{x:g.l,y:g.h-27,fill:"currentColor","font-size":11},"M1 · UTC · فاصله‌های زمانی با خط‌چین · خروج OHLC در پایان کندل ثبت می‌شود"));
}
async function loadReport(){
  if(!job.id)throw Error("ابتدا Optimization را اجرا کنید");
  const loaded=await api("/"+job.id+"/report");window.resetOptimizationReport();report=loaded;$("reportBody").hidden=false;$("reportJson").disabled=false;$("reportPrint").disabled=false;
  summary();heatControls();await window.loadBestScenario?.(report);$("equityIds").value=report.training.filter(r=>r.metrics.trades>0).slice(0,3).map(r=>r.id).join(",");$("tradeScenario").value=report.training.find(r=>r.metrics.trades>0)?.id||report.training[0]?.id||"";
  hint("گزارش "+report.job.id+" · "+report.job.status+" · "+report.training.length+" ترکیب");
  if($("equityIds").value){try{await equity();await tradeLoad();}catch(e){hint("خلاصه گزارش آماده است؛ جزئیات نمودار: "+e.message);}}
  else {clear("equityPlot");$("equityPlot").textContent="ترکیب دارای معامله یافت نشد.";clear("candlePlot");}
}
window.resetOptimizationReport=()=>{window.resetBestScenario?.();report=null;tradeDetail=null;candlePage=null;$("reportBody").hidden=true;$("reportJson").disabled=true;$("reportPrint").disabled=true;clear("equityPlot");clear("equityLegend");clear("candlePlot");clear("tradeTable");clear("tradeSelect");$("tradeInfo").textContent="";hint("پس از توقف یا اتمام تست گزارش قابل بررسی است.");};
window.selectOptimizationResult=(id,phase="training")=>wrap(async()=>{if(!report||report.job.id!==job.id)await loadReport();$("chartPhase").value=phase;$("tradeScenario").value=id;$("equityIds").value=id;await equity();await tradeLoad();$("analysisPanel").scrollIntoView({behavior:"smooth"});});
$("loadReport").onclick=()=>wrap(loadReport);
$("heatX").onchange=$("heatY").onchange=heatFilters;$("heatMetric").onchange=heat;
$("equityLoad").onclick=()=>wrap(equity);$("tradeLoad").onclick=()=>wrap(tradeLoad);
$("tradeSelect").onchange=$("rangeJump").onclick=()=>wrap(()=>showTrade("entry"));
$("exitJump").onclick=()=>wrap(()=>showTrade("exit"));
$("candlePrev").onclick=()=>wrap(()=>candles((candlePage?.candles[0].time??chartCenter)-600));
$("candleNext").onclick=()=>wrap(()=>candles((candlePage?.candles.at(-1).time??chartCenter)+600));
$("chartPhase").onchange=()=>{tradeDetail=null;candlePage=null;clear("equityPlot");clear("equityLegend");clear("candlePlot");clear("tradeTable");clear("tradeSelect");$("tradeInfo").textContent="بازه انتخاب شد؛ نمایش را دوباره اجرا کنید.";};
$("reportJson").onclick=()=>download("HPR-report-"+report.job.id+".json",JSON.stringify(report,null,2),"application/json");
$("reportPrint").onclick=()=>window.print();
$("validationCsv").onclick=()=>{const cols=["trades","net_profit","win_rate","profit_factor","max_drawdown","max_drawdown_pct","ambiguous_exits","end_of_data_exits"];download("HPR-OOS-"+report.job.id+".csv",["rank,id,sizing_mode,risk_percent,"+Object.keys(fields).join(",")+","+cols.map(x=>"train_"+x).join(",")+","+cols.map(x=>"oos_"+x).join(","),...report.validation.map(r=>[r.rank,r.id,r.training.parameters.sizing_mode||"fixed_volume",r.training.parameters.risk_percent??"",...Object.keys(fields).map(k=>r.training.parameters[k]),...cols.map(k=>r.training.metrics[k]??""),...cols.map(k=>r.validation.metrics[k]??"")].join(","))].join("\n"),"text/csv");};
})();
