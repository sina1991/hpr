(() => {
 const $=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2);
 let session=null,state=null,running=false,timer=null,busy=false,picking=false,focused=null;
 const ids=Object.fromEntries(['liveLimit','showGaps','showAllGaps','showTrades','chartTF','chartType','showSMA','zoomIn','zoomOut','panLeft','panRight','chartLive','chartExpand','drawLevel','clearLevels','liveQuote','liveDetail'].map(k=>[k,'rp-'+k]));
 ids.livePrice='replayChart';
 const graph=HPRChart({ids,maxBars:1000});
 const stamp=x=>new Date(x*1000).toISOString().slice(0,19).replace('T',' ');
 const field=x=>new Date(x*1000).toISOString().slice(0,16);
 const parse=id=>Math.floor(Date.parse($(id).value+'Z')/1000);
 function pause(){running=false;clearTimeout(timer);timer=null;$('replayPlay').disabled=false}
 const visible=m=>$(m==="immediate"?"displayImmediate":"displayPullback").checked;
 const styles=()=>Object.fromEntries(["ENTRY","SL","TP"].map(k=>[k,{color:$("color"+k).value,dash:$("dash"+k).value,width:Math.max(1,Math.min(5,Number($("width"+k).value)||1))}]));
 for(const id of ["displayImmediate","displayPullback",...["ENTRY","SL","TP"].flatMap(k=>["color"+k,"dash"+k,"width"+k])])$(id).addEventListener("input",draw);
 function draw(){
   if(!state)return;
   $('replayQuote').textContent=stamp(state.clock)+' UTC | '+fmt(state.price)+' USD';
   const candles=[...state.candles.map(b=>({...b,is_open:false})),...(state.partial?[{...state.partial,is_open:true}]:[])];
   const results=['immediate','pullback'].filter(visible).map(strategy=>({strategy,trades:[...state.open_trades,...state.closed_trades].filter(t=>t.strategy===strategy)}));
   graph.setData({candles,events:state.events,results,levels:[...state.open_trades,...state.pending_orders,...(focused?[focused]:[])].filter(t=>visible(t.strategy)),lineStyles:styles()});
   const side=t=>t.direction===1?'Long':'Short';
   const action=(id,rows,fn)=>Array.from($(id).tBodies[0].rows).forEach((r,i)=>{let b=document.createElement('button');b.type='button';b.textContent=id==='replayClosed'?'نمایش روی چارت':id==='replayPending'?'لغو':'بستن';b.onclick=()=>fn(rows[i]);r.insertCell().append(b)});
   table('replayOpen',['روش','جهت','سیگنال UTC','ورود UTC','Entry','SL','TP','حجم','PnL','عملیات'],state.open_trades.map(t=>[t.strategy,side(t),stamp(t.signal_time),stamp(t.entry_time),fmt(t.entry_price),fmt(t.sl),fmt(t.tp),fmt(t.quantity),fmt(t.unrealized),'']));
   action('replayOpen',state.open_trades,t=>manual('close',t.strategy));
   table('replayClosed',['روش','جهت','Entry','SL','TP','Exit','ورود UTC','خروج UTC','علت','سود ناخالص','کارمزد','سود خالص'],state.closed_trades.map(t=>[t.strategy,side(t),fmt(t.entry_price),fmt(t.sl),fmt(t.tp),fmt(t.exit_price),stamp(t.entry_time),stamp(t.exit_time),t.reason,fmt(t.gross_profit),fmt(t.commission),fmt(t.net_profit)]));
   action('replayClosed',state.closed_trades,t=>inspectTrade(t));
   table('replayPending',['روش','نوع','جهت','قیمت مرجع/Limit','SL','TP','ایجاد UTC','انقضا UTC'],state.pending_orders.map(t=>[t.strategy,t.type,side(t),fmt(t.requested_price),fmt(t.sl),fmt(t.tp),stamp(t.created_at),t.expires_at==null?'—':stamp(t.expires_at)]));
   action('replayPending',state.pending_orders,t=>manual('cancel',t.strategy));
   table('replayOrders',['شناسه','روش','نوع','جهت','قیمت','SL','TP','وضعیت','زمان UTC'],state.order_history.map(t=>[t.id,t.strategy,t.type,side(t),fmt(t.requested_price),fmt(t.sl),fmt(t.tp),t.status,stamp(t.resolved_at)]));
   const totals=Object.entries(state.totals),sum=k=>totals.reduce((a,[,v])=>a+v[k],0);
   const row=(m,v)=>[m,v.open,v.closed,fmt(v.realized),fmt(v.unrealized),fmt(v.realized+v.unrealized)];
   table('replayTotals',['روش','باز','بسته','Realized','Unrealized','مجموع'],[...totals.map(([m,v])=>row(m,v)),row('جمع حساب‌های مستقل',{open:sum('open'),closed:sum('closed'),realized:sum('realized'),unrealized:sum('unrealized')})]);
   if(state.finished){pause();$('replayStatus').textContent='پایان داده — موقعیت‌های باز حفظ می‌شوند'}
 }
 async function request(url,method){const r=await fetch(url,{method});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'درخواست نامعتبر');return j}
 async function inspectTrade(t){
   if(busy||!session)return;pause();busy=true;
   try{const detail=await request('/research/replay/'+session+'/trade/'+t.id,'GET');
     focused=t;graph.setData({candles:detail.candles,events:detail.events,results:[{strategy:t.strategy,trades:[t]}],levels:[t],lineStyles:styles()},{reset:true});
     graph.focus(t.entry_time);$('replayChart').scrollIntoView({block:'center'});$('replayStatus').textContent='نمای معامله بسته‌شده؛ برای ادامه Replay دکمه Play را بزنید';
   }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}
 }
 async function manual(action,strategy){if(busy||!session)return;pause();busy=true;try{state=await request('/research/replay/'+session+'/action?'+new URLSearchParams({action,strategy}),'POST');draw()}catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 async function init(){if(busy)return;pause();busy=true;try{
   if(session)await request('/research/replay/'+session,'DELETE');session=null;state=null;focused=null;graph.setData({candles:[],events:[],results:[]},{reset:true});
   let q=new URLSearchParams(new FormData($('form')));q.set("strategies",selectedStrategies());const start=parse('replayStart'),end=parse('replayEnd');
   if(!Number.isFinite(start)||!Number.isFinite(end))throw Error('مبدأ و پایان را انتخاب کنید');
   q.set('start',start);q.set('end',end);q.set('mode',$('replayMode').value);
   state=await request('/research/replay?'+q,'POST');session=state.session;draw();$('replayStatus').textContent='آماده Play';
 }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 function schedule(){if(!running||!state||state.finished)return;timer=setTimeout(step,Math.max(30,state.next_delay*1000/Number($('replaySpeed').value)))}
 async function step(){if(busy||!session||state?.finished)return;busy=true;try{state=await request('/research/replay/'+session+'/step','POST');draw()}catch(e){pause();$('replayStatus').textContent=e.message}finally{busy=false;if(running)schedule()}}
 $('replayInit').onclick=init;$('replayPlay').onclick=()=>{if(!session||busy||state.finished||running)return;focused=null;draw();running=true;$('replayPlay').disabled=true;$('replayStatus').textContent='در حال بازپخش';schedule()};
 $('replayPause').onclick=()=>{pause();$('replayStatus').textContent='متوقف شده'};$('replayStep').onclick=()=>{pause();step()};
 $('replaySpeed').onchange=()=>{if(running&&!busy){clearTimeout(timer);schedule()}};
 $('replayPick').onclick=()=>{picking=true;$('replayStatus').textContent='روی یک کندل نمودار زنده کلیک کنید'};
 window.addEventListener('hpr-candle-selected',e=>{if(picking){$('replayStart').value=field(e.detail);picking=false;$('replayStatus').textContent='مبدأ انتخاب شد؛ بازه را آماده‌سازی کنید'}});
 $('replayExport').onclick=()=>{if(!state)return;let u=URL.createObjectURL(new Blob([JSON.stringify(state)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='hpr-replay.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};

 fetch('/research/status').then(r=>r.json()).then(s=>{if(s.last!=null){$('replayStart').value=field(Math.max(s.first,s.last-3600));$('replayEnd').value=field(s.last+60)}}).catch(()=>{});
 fetch('/research/samples').then(r=>r.json()).then(s=>{$('sampleStatus').textContent='مشاهدات ثبت‌شده: '+s.count+(s.first!=null?' | از '+stamp(s.first)+' UTC':'')}).catch(()=>{});
})();
