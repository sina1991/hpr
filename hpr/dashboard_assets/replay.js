(() => {
 const $=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2);
 const quote=x=>x==null?'—':Number(x).toFixed(marketPriceDigits);
 let session=null,state=null,running=false,timer=null,busy=false,picking=false,focused=null,playhead=null;
 let showing=false, applied="";
 const settings=()=>new URLSearchParams([...new FormData($('form')),["strategies",selectedStrategies()],["start",$('start').value],["end",$('end').value],["settings_revision",strategySettingsRevision],["mode",$('replayMode').value]]).toString();
 $('form').addEventListener("invalid",e=>{for(let el=e.target;el;el=el.parentElement)if(el.tagName==="DETAILS")el.open=true},true);
 const lineTypes={dash:'dashed',solid:'solid',dot:'dotted'};
 for(const group of document.querySelectorAll('[data-line-style]')){
   const color=$(group.dataset.lineStyle),dash=group.querySelector('select');
   const width=group.querySelector('input[type="number"]'),preview=group.querySelector('.line-preview');
   const update=()=>{
     preview.style.setProperty('--line-color',color.value);
     preview.style.setProperty('--line-type',lineTypes[dash.value]);
     preview.style.setProperty('--line-width',Math.max(1,Math.min(5,Number(width.value)||1))+'px');
   };
   group.addEventListener('input',update);
   update();
 }
 function frame(snapshot,reset=false,focus=null){
   showing=true;
   window.dispatchEvent(new CustomEvent("hpr-replay-frame",{detail:{snapshot,reset,focus}}));
 }
 const stamp=x=>new Date(x*1000).toISOString().slice(0,19).replace('T',' ');
 const field=x=>new Date(x*1000).toISOString().slice(0,16);
 const parse=id=>Math.floor(Date.parse($(id).value+'Z')/1000);
 function pause(){running=false;clearTimeout(timer);timer=null;playhead=null;$('replayPlay').textContent='▶ پخش'}
 const visible=m=>$("display"+strategyControls[m]).checked;
 for(const name of Object.values(strategyControls))$("display"+name).addEventListener("input",draw);
 const tabs=[...document.querySelectorAll('[data-trade-tab]')];
 for(const tab of tabs)tab.onclick=()=>{
   for(const item of tabs){
     const active=item===tab;
     item.setAttribute('aria-pressed',String(active));
     $(item.dataset.tradeTab).parentElement.hidden=!active;
   }
 };
 function scopedReplay(){
   if(activeStrategy==='compare')return state;
   const byStrategy=items=>items.filter(item=>item.strategy===activeStrategy);
   return {...state,
     open_trades:byStrategy(state.open_trades),closed_trades:byStrategy(state.closed_trades),
     pending_orders:byStrategy(state.pending_orders),order_history:byStrategy(state.order_history),
     totals:Object.fromEntries(Object.entries(state.totals).filter(([mode])=>mode===activeStrategy)),
     strategy_settings:Object.fromEntries(Object.entries(state.strategy_settings??{}).filter(([mode])=>mode===activeStrategy)),
     events:state.events.filter(event=>event.qualified_strategies?.includes(activeStrategy)),
   };
 }
 function reportTable(id,headers,rows,pnlColumns=[]){
   table(id,headers,rows);
   const body=$(id).tBodies[0];
   for(const row of body.rows)for(const column of pnlColumns){
     const cell=row.cells[column],value=Number(cell.textContent);
     if(value)cell.classList.add(value>0?'pnl-up':'pnl-down');
   }
 }
 function draw({chart=true}={}){
   if(!state)return;
   $('replayQuote').hidden=!showing;
   $('replayQuote').textContent=stamp(state.clock)+' UTC | '+quote(state.price)+' USD';
   const candles=[...state.candles.map(b=>({...b,is_open:false})),...(state.partial?[{...state.partial,is_open:true}]:[])];
   const results=Object.keys(strategyControls).filter(visible).map(strategy=>({strategy,trades:[...state.open_trades,...state.closed_trades].filter(t=>t.strategy===strategy)}));
   if(showing&&chart)frame({candles,events:state.events,results,levels:[...state.open_trades,...state.pending_orders,...(focused?[focused]:[])].filter(t=>visible(t.strategy))});
   const view=scopedReplay(),included=Object.keys(view.totals).length>0;
   const chain=view.paper_chain;
   const tradeCode=t=>t.cycle==null?(t.trade_ref??t.id):t.cycle+'/'+t.stage+'/'+t.step;
   const count=view.open_trades.length+view.closed_trades.length;
   $('tradeCount').textContent=count?' · '+count:'';
   $('replayExport').disabled=!included;
   $('tradeReportState').textContent=!included?'Replay فعلی شامل این استراتژی نیست.':[chain?'مانده: '+fmt(chain.balance)+' USD · دوره '+chain.cycle+' · مرحله '+chain.stage+' · پله '+chain.step:'',chainStatus[chain?.status],count?'':view.pending_orders.length?'سفارش در صف است.':view.order_history.some(o=>o.rejection)?'سفارش با سطح نامعتبر رد شد. تاریخچه سفارش‌ها را ببینید.':'تا این لحظه معامله‌ای ثبت نشده است.',state.mode==='hybrid'&&state.coverage?'پوشش (دقیقه) · 10s: '+state.coverage.sample_minutes+' · M1: '+state.coverage.m1_minutes:''].filter(Boolean).join(' | ');
   const side=t=>t.direction===1?'Long':'Short';
   const action=(id,rows,fn)=>Array.from($(id).tBodies[0].rows).forEach((r,i)=>{let b=document.createElement('button');b.type='button';b.textContent=id==='replayClosed'?'نمایش روی چارت':id==='replayPending'?'لغو':'بستن';b.onclick=()=>fn(rows[i]);if(rows[i].strategy==='paper_chain'&&id!=='replayClosed')return;(r.cells.length<$(id).tHead.rows[0].cells.length?r.insertCell():r.cells[r.cells.length-1]).append(b)});
   reportTable('replayOpen',['کد','روش','جهت','سیگنال UTC','ورود UTC','Entry','SL','TP','حجم','PnL','عملیات'],view.open_trades.map(t=>[tradeCode(t),t.strategy,side(t),stamp(t.signal_time),stamp(t.entry_time),quote(t.entry_price),quote(t.sl),quote(t.tp),fmt(t.quantity),fmt(t.unrealized)]),[9]);
   action('replayOpen',view.open_trades,t=>manual('close',t.strategy));
   reportTable('replayClosed',['کد','روش','جهت','Entry','SL','TP','Exit','ورود UTC','خروج UTC','علت','سود ناخالص','کارمزد','سود خالص','نمودار'],view.closed_trades.map(t=>[tradeCode(t),t.strategy,side(t),quote(t.entry_price),quote(t.sl),quote(t.tp),quote(t.exit_price),stamp(t.entry_time),stamp(t.exit_time),t.reason+(t.exit_ambiguous?" · ترتیب نامعلوم":t.exit_evidence==="m1_range"?" · سایه M1":t.exit_evidence==="sample_10s"?" · 10s":""),fmt(t.gross_profit),fmt(t.commission),fmt(t.net_profit),'']),[10,12]);
   action('replayClosed',view.closed_trades,t=>inspectTrade(t));
   table('replayPending',['کد','روش','نوع','جهت','قیمت مرجع/Limit','SL','TP','ایجاد UTC','انقضا UTC','عملیات'],view.pending_orders.map(t=>[tradeCode(t),t.strategy,t.type,side(t),quote(t.requested_price),quote(t.sl),quote(t.tp),stamp(t.created_at),t.expires_at==null?'—':stamp(t.expires_at)]));
   action('replayPending',view.pending_orders,t=>manual('cancel',t.strategy));
   table('replayOrders',['شناسه','روش','نوع','جهت','قیمت','SL','TP','وضعیت','زمان UTC'],view.order_history.map(t=>[tradeCode(t),t.strategy,t.type,side(t),quote(t.requested_price),quote(t.sl),quote(t.tp),t.rejection==='levels_at_signal'?'رد شد · سطح نامعتبر نسبت به ورود':t.rejection==='levels_at_fill'?'رد شد · سطح نامعتبر در قیمت اجرا':t.status,stamp(t.resolved_at)]));
   const totals=Object.entries(view.totals),sum=k=>totals.reduce((a,[,v])=>a+v[k],0);
   const row=(m,v)=>[m,v.open,v.closed,fmt(v.realized),fmt(v.unrealized),fmt(v.unrealized==null?v.realized:v.realized+v.unrealized)];
   reportTable('replayTotals',['روش','باز','بسته','Realized','Unrealized','مجموع'],[...totals.map(([m,v])=>row(strategyLabel(m),v)),...(totals.length>1?[row('جمع حساب‌های مستقل',{open:sum('open'),closed:sum('closed'),realized:sum('realized'),unrealized:sum('unrealized')})]:[])],[3,4,5]);
   if(state.finished&&showing){pause();$('replayStatus').textContent='پایان داده — موقعیت‌های باز حفظ می‌شوند'}
 }
 async function request(url,method){const r=await fetch(url,{method});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'درخواست نامعتبر');return j}
 async function inspectTrade(t){
   if(busy||!session)return;pause();busy=true;
   try{const detail=await request('research/replay/'+session+'/trade/'+t.id,'GET');
     focused=t;$('showTrades').checked=true;frame({candles:detail.candles,events:detail.events,results:[{strategy:t.strategy,trades:[t]}],levels:[t]},true,t.entry_time);
     $('livePrice').scrollIntoView({block:'center'});$('replayStatus').textContent='نمای معامله بسته‌شده؛ برای ادامه Replay دکمه Play را بزنید';
   }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}
 }
 async function manual(action,strategy){if(busy||!session)return;pause();busy=true;try{state=await request('research/replay/'+session+'/action?'+new URLSearchParams({action,strategy}),'POST');draw()}catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 async function init(play=false){if(busy||!$('form').reportValidity())return;const scope=activeStrategy;pause();busy=true;try{

   let q=researchParams();const start=parse('start'),end=parse('end');
   if(!Number.isFinite(start)||!Number.isFinite(end)||end<start)throw Error('مبدأ و پایان را انتخاب کنید');
   q.set('start',start);q.set('end',end+60);q.set('mode',$('replayMode').value);
   if(session)await request('research/replay/'+session,'DELETE');
   session=null;state=null;focused=null;
   const submitted=settings();
   state=await request('research/replay?'+q,'POST');session=state.session;applied=submitted;showing=true;draw();$('replayStatus').textContent='آماده';
   if(activeStrategy===scope)$('tradeReport').open=true;
   if(play)playSession();
 }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 function schedule(previousFrame=performance.now()){
   if(!running||!state||state.finished)return;
   const speed=Number($('replaySpeed').value);
   // Fast playback processes every observation while targeting one redraw per 100 ms.
   const fast=speed>120,clock=Math.max(state.clock,playhead??state.clock);
   const next=state.clock+state.next_delay;
   const delay=Math.max(fast?100:30,(next-clock)*1000/speed);
   const advanceSeconds=fast?Math.min(120,Math.floor(clock+delay*speed/1000-state.clock)):0;
   timer=setTimeout(()=>{
     playhead=fast?state.clock+advanceSeconds:null;
     step(advanceSeconds);
   },Math.max(0,previousFrame+delay-performance.now()));
 }
 async function step(advanceSeconds=0){
   if(busy||!session||state?.finished)return;
   busy=true;
   const frame=performance.now(),query=advanceSeconds?'?advance_seconds='+advanceSeconds:'';
   try{state=await request('research/replay/'+session+'/step'+query,'POST');draw()}
   catch(e){pause();$('replayStatus').textContent=e.message}
   finally{busy=false;if(running)schedule(frame)}
 }
 function playSession(){focused=null;showing=true;draw();running=true;$('replayPlay').textContent='Ⅱ مکث';$('replayStatus').textContent='در حال بازپخش';schedule()}
 $('replayInit').onclick=()=>init();
 $('replayPlay').onclick=()=>{if(busy)return;if(running){pause();$('replayStatus').textContent='مکث';return}if(!session||state.finished||settings()!==applied){init(true);return}playSession()};
 $('replayStep').onclick=async()=>{pause();if(!session||settings()!==applied)await init();if(!session||settings()!==applied)return;showing=true;step()};
 window.addEventListener('hpr-replay-exit',()=>{showing=false;pause();picking=false;$('replayStatus').textContent='';$('replayQuote').hidden=true});
 $('replaySpeed').onchange=()=>{playhead=null;if(running&&!busy){clearTimeout(timer);schedule()}};
 $('replayPick').onclick=()=>{picking=true;$('replayStatus').textContent='روی یک کندل نمودار زنده کلیک کنید'};
 window.addEventListener('hpr-candle-selected',e=>{
   if(!picking)return;
   $('start').value=field(e.detail);
   $('start').dispatchEvent(new Event('input',{bubbles:true}));
   picking=false;
   $('replayStatus').textContent='مبدأ انتخاب شد؛ بازه را آماده‌سازی کنید';
 });
 $('startStrategyReplay').onclick=()=>init(true);
 window.addEventListener('hpr-strategy-tab-changed',()=>draw({chart:false}));
 $('replayExport').onclick=()=>{
   if(state)downloadJSON(scopedReplay(),'hpr-replay-'+marketSymbol+'-'+activeStrategy+'.json');
 };

 fetch('research/samples?'+marketQuery).then(r=>r.json()).then(s=>{$('sampleStatus').textContent='مشاهدات ثبت‌شده: '+s.count+(s.first!=null?' | از '+stamp(s.first)+' UTC':'')}).catch(()=>{});
})();
