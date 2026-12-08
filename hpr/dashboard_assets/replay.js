(() => {
 const $=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2);
 let session=null,state=null,running=false,timer=null,busy=false,picking=false,focused=null;
 let showing=false, applied="";
 const settings=()=>new URLSearchParams([...new FormData($('form')),["strategies",selectedStrategies()],["start",$('start').value],["end",$('end').value],["mode",$('replayMode').value]]).toString();
 $('form').addEventListener("invalid",e=>{for(let el=e.target;el;el=el.parentElement)if(el.tagName==="DETAILS")el.open=true},true);
 function frame(snapshot,reset=false,focus=null){
   showing=true;
   window.dispatchEvent(new CustomEvent("hpr-replay-frame",{detail:{snapshot,reset,focus}}));
 }
 const stamp=x=>new Date(x*1000).toISOString().slice(0,19).replace('T',' ');
 const field=x=>new Date(x*1000).toISOString().slice(0,16);
 const parse=id=>Math.floor(Date.parse($(id).value+'Z')/1000);
 function pause(){running=false;clearTimeout(timer);timer=null;$('replayPlay').textContent='▶ پخش'}
 const visible=m=>$(m==="immediate"?"displayImmediate":"displayPullback").checked;
 const styles=()=>Object.fromEntries(["ENTRY","SL","TP"].map(k=>[k,{color:$("color"+k).value,dash:$("dash"+k).value,width:Math.max(1,Math.min(5,Number($("width"+k).value)||1))}]));
 for(const id of ["displayImmediate","displayPullback",...["ENTRY","SL","TP"].flatMap(k=>["color"+k,"dash"+k,"width"+k])])$(id).addEventListener("input",draw);
 const tabs=[...document.querySelectorAll('[data-trade-tab]')];
 for(const tab of tabs)tab.onclick=()=>{
   for(const item of tabs){
     const active=item===tab;
     item.setAttribute('aria-pressed',String(active));
     $(item.dataset.tradeTab).parentElement.hidden=!active;
   }
 };
 $('showTradeReport').onclick=()=>{
   $('tradeReport').open=true;
   $('tradeReport').scrollIntoView({block:'nearest'});
 };
 function reportTable(id,headers,rows,pnlColumns=[]){
   table(id,headers,rows);
   const body=$(id).tBodies[0];
   for(const row of body.rows)for(const column of pnlColumns){
     const cell=row.cells[column],value=Number(cell.textContent);
     if(value)cell.classList.add(value>0?'pnl-up':'pnl-down');
   }
 }
 const rejectionLabels={
   levels_at_signal:'سطح نامعتبر نسبت به ورود',
   levels_at_fill:'سطح نامعتبر در قیمت اجرا',
   minimum_lot_exceeds_risk:'حداقل لات از بودجهٔ ریسک بیشتر است',
   invalid_stop_or_entry:'استاپ یا ورود نامعتبر',
   stop_off_tick:'استاپ با گام قیمت نماد سازگار نیست',
   limit_off_tick:'قیمت Limit با گام قیمت نماد سازگار نیست',
   invalid_direct_tp:'هدف دستی نامعتبر',
   direct_tp_has_no_net_profit:'هدف دستی پس از هزینه سود ندارد',
 };
 const orderStatus=t=>t.rejection?'رد شد · '+(rejectionLabels[t.rejection]??t.rejection):t.status;
 function draw(){
   if(!state)return;
   $('replayQuote').hidden=!showing;
   $('replayQuote').textContent=stamp(state.clock)+' UTC | '+fmt(state.price)+' USD';
   const candles=[...state.candles.map(b=>({...b,is_open:false})),...(state.partial?[{...state.partial,is_open:true}]:[])];
   const results=['immediate','pullback'].filter(visible).map(strategy=>({strategy,trades:[...state.open_trades,...state.closed_trades].filter(t=>t.strategy===strategy)}));
   if(showing)frame({candles,events:state.events,results,levels:[...state.open_trades,...state.pending_orders,...(focused?[focused]:[])].filter(t=>visible(t.strategy)),lineStyles:styles()});
   const count=state.open_trades.length+state.closed_trades.length;
   $('tradeCount').textContent=count?' · '+count:'';
   $('replayExport').disabled=false;
   $('tradeReportState').textContent=[count?'':state.pending_orders.length?'سفارش در صف است.':state.order_history.some(o=>o.rejection)?'سفارش رد شد. تاریخچه سفارش‌ها را ببینید.':'تا این لحظه معامله‌ای ثبت نشده است.',state.mode==='hybrid'&&state.coverage?'پوشش (دقیقه) · 10s: '+state.coverage.sample_minutes+' · M1: '+state.coverage.m1_minutes:''].filter(Boolean).join(' | ');
   const side=t=>t.direction===1?'Long':'Short';
   const action=(id,rows,fn)=>Array.from($(id).tBodies[0].rows).forEach((r,i)=>{let b=document.createElement('button');b.type='button';b.textContent=id==='replayClosed'?'نمایش روی چارت':id==='replayPending'?'لغو':'بستن';b.onclick=()=>fn(rows[i]);(r.cells.length<$(id).tHead.rows[0].cells.length?r.insertCell():r.cells[r.cells.length-1]).append(b)});
   reportTable('replayOpen',['کد','روش','جهت','سیگنال UTC','ورود UTC','Entry','SL','TP','لات','ریسک ($)','PnL','عملیات'],state.open_trades.map(t=>[t.trade_ref??t.id,t.strategy,side(t),stamp(t.signal_time),stamp(t.entry_time),fmt(t.entry_price),fmt(t.sl),fmt(t.tp),t.lot_size??'—',fmt(t.actual_risk_usd),fmt(t.unrealized)]),[10]);
   action('replayOpen',state.open_trades,t=>manual('close',t.strategy));
   reportTable('replayClosed',['کد','روش','جهت','Entry','SL','TP','Exit','ورود UTC','خروج UTC','علت','سود ناخالص','کارمزد','سود خالص','لات','ریسک ($)','سواپ','نمودار'],state.closed_trades.map(t=>[t.trade_ref??t.id,t.strategy,side(t),fmt(t.entry_price),fmt(t.sl),fmt(t.tp),fmt(t.exit_price),stamp(t.entry_time),stamp(t.exit_time),t.reason+(t.exit_ambiguous?" · ترتیب نامعلوم":t.exit_evidence==="m1_range"?" · سایه M1":t.exit_evidence==="sample_10s"?" · 10s":""),fmt(t.gross_profit),fmt(t.commission),fmt(t.net_profit),t.lot_size??'—',fmt(t.actual_risk_usd),fmt(t.swap),'']),[10,12]);
   action('replayClosed',state.closed_trades,t=>inspectTrade(t));
   table('replayPending',['کد','روش','نوع','جهت','قیمت مرجع/Limit','SL','TP','ایجاد UTC','انقضا UTC','عملیات'],state.pending_orders.map(t=>[t.trade_ref??t.id,t.strategy,t.type,side(t),fmt(t.requested_price),fmt(t.sl),fmt(t.tp),stamp(t.created_at),t.expires_at==null?'—':stamp(t.expires_at)]));
   action('replayPending',state.pending_orders,t=>manual('cancel',t.strategy));
   table('replayOrders',['شناسه','روش','نوع','جهت','قیمت','SL','TP','وضعیت','زمان UTC'],state.order_history.map(t=>[t.trade_ref??t.id,t.strategy,t.type,side(t),fmt(t.requested_price),fmt(t.sl),fmt(t.tp),orderStatus(t),stamp(t.resolved_at)]));
   const totals=Object.entries(state.totals),sum=k=>totals.reduce((a,[,v])=>a+v[k],0);
   const row=(m,v)=>[m,v.open,v.closed,fmt(v.realized),fmt(v.unrealized),fmt(v.realized+v.unrealized)];
   reportTable('replayTotals',['روش','باز','بسته','Realized','Unrealized','مجموع'],[...totals.map(([m,v])=>row(m,v)),row('جمع حساب‌های مستقل',{open:sum('open'),closed:sum('closed'),realized:sum('realized'),unrealized:sum('unrealized')})],[3,4,5]);
   if(state.finished&&showing){pause();$('replayStatus').textContent='پایان داده — موقعیت‌های باز حفظ می‌شوند'}
 }
 async function request(url,method){const r=await fetch(url,{method});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'درخواست نامعتبر');return j}
 async function inspectTrade(t){
   if(busy||!session)return;pause();busy=true;
   try{const detail=await request('/research/replay/'+session+'/trade/'+t.id,'GET');
     focused=t;$('showTrades').checked=true;frame({candles:detail.candles,events:detail.events,results:[{strategy:t.strategy,trades:[t]}],levels:[t],lineStyles:styles()},true,t.entry_time);
     $('livePrice').scrollIntoView({block:'center'});$('replayStatus').textContent='نمای معامله بسته‌شده؛ برای ادامه Replay دکمه Play را بزنید';
   }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}
 }
 async function manual(action,strategy){if(busy||!session)return;pause();busy=true;try{state=await request('/research/replay/'+session+'/action?'+new URLSearchParams({action,strategy}),'POST');draw()}catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 async function init(play=false){if(busy||!$('form').reportValidity())return;pause();busy=true;try{

   let q=researchParams();q.set("strategies",selectedStrategies());const start=parse('start'),end=parse('end');
   if(!Number.isFinite(start)||!Number.isFinite(end)||end<start)throw Error('مبدأ و پایان را انتخاب کنید');
   q.set('start',start);q.set('end',end+60);q.set('mode',$('replayMode').value);
   if(session)await request('/research/replay/'+session,'DELETE');
   session=null;state=null;focused=null;
   const submitted=settings();
   state=await request('/research/replay?'+q,'POST');session=state.session;applied=submitted;showing=true;draw();$('replayStatus').textContent='آماده';
   if(play)playSession();
 }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 function schedule(){if(!running||!state||state.finished)return;timer=setTimeout(step,Math.max(30,state.next_delay*1000/Number($('replaySpeed').value)))}
 async function step(){if(busy||!session||state?.finished)return;busy=true;try{state=await request('/research/replay/'+session+'/step','POST');draw()}catch(e){pause();$('replayStatus').textContent=e.message}finally{busy=false;if(running)schedule()}}
 function playSession(){focused=null;showing=true;draw();running=true;$('replayPlay').textContent='Ⅱ مکث';$('replayStatus').textContent='در حال بازپخش';schedule()}
 $('replayInit').onclick=()=>init();
 $('replayPlay').onclick=()=>{if(busy)return;if(running){pause();$('replayStatus').textContent='مکث';return}if(!session||state.finished||settings()!==applied){init(true);return}playSession()};
 $('replayStep').onclick=async()=>{pause();if(!session||settings()!==applied)await init();if(!session||settings()!==applied)return;showing=true;step()};
 window.addEventListener('hpr-replay-exit',()=>{showing=false;pause();picking=false;$('replayStatus').textContent='';$('replayQuote').hidden=true});
 $('replaySpeed').onchange=()=>{if(running&&!busy){clearTimeout(timer);schedule()}};
 $('replayPick').onclick=()=>{picking=true;$('replayStatus').textContent='روی یک کندل نمودار زنده کلیک کنید'};
 window.addEventListener('hpr-candle-selected',e=>{if(picking){$('start').value=field(e.detail);picking=false;$('replayStatus').textContent='مبدأ انتخاب شد؛ بازه را آماده‌سازی کنید'}});
 $('replayExport').onclick=()=>{if(!state)return;let u=URL.createObjectURL(new Blob([JSON.stringify(state)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='hpr-replay.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};

 fetch('/research/samples').then(r=>r.json()).then(s=>{$('sampleStatus').textContent='مشاهدات ثبت‌شده: '+s.count+(s.first!=null?' | از '+stamp(s.first)+' UTC':'')}).catch(()=>{});
})();
