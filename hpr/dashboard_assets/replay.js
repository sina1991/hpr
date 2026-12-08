(() => {
 const $=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2);
 let session=null,state=null,running=false,timer=null,busy=false,picking=false;
 const ids=Object.fromEntries(['liveLimit','showGaps','showAllGaps','showTrades','chartTF','chartType','showSMA','zoomIn','zoomOut','panLeft','panRight','chartLive','chartExpand','drawLevel','clearLevels','liveQuote','liveDetail'].map(k=>[k,'rp-'+k]));
 ids.livePrice='replayChart';
 const graph=HPRChart({ids,maxBars:1000});
 const stamp=x=>new Date(x*1000).toISOString().slice(0,19).replace('T',' ');
 const field=x=>new Date(x*1000).toISOString().slice(0,16);
 const parse=id=>Math.floor(Date.parse($(id).value+'Z')/1000);
 function pause(){running=false;clearTimeout(timer);timer=null;$('replayPlay').disabled=false}
 function draw(){
   if(!state)return;
   $('replayQuote').textContent=stamp(state.clock)+' UTC | '+fmt(state.price)+' USD';
   const candles=[...state.candles.map(b=>({...b,is_open:false})),...(state.partial?[{...state.partial,is_open:true}]:[])];
   const results=['immediate','pullback'].map(strategy=>({strategy,trades:[...state.open_trades,...state.closed_trades].filter(t=>t.strategy===strategy)}));
   graph.setData({candles,events:state.events,results});
   table('replayOpen',['روش','جهت','زمان ورود','قیمت ورود','PnL'],state.open_trades.map(t=>[t.strategy,t.direction===1?'Long':'Short',stamp(t.entry_time),fmt(t.entry_price),fmt(t.unrealized)]));
   table('replayClosed',['روش','جهت','ورود','خروج','سود'],state.closed_trades.map(t=>[t.strategy,t.direction===1?'Long':'Short',stamp(t.entry_time),stamp(t.exit_time),fmt(t.net_profit)]));
   if(state.finished){pause();$('replayStatus').textContent='پایان داده — موقعیت‌های باز حفظ می‌شوند'}
 }
 async function request(url,method){const r=await fetch(url,{method});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'درخواست نامعتبر');return j}
 async function init(){if(busy)return;pause();busy=true;try{
   if(session)await request('/research/replay/'+session,'DELETE');session=null;state=null;graph.setData({candles:[],events:[],results:[]},{reset:true});
   let q=new URLSearchParams(new FormData($('form')));const start=parse('replayStart'),end=parse('replayEnd');
   if(!Number.isFinite(start)||!Number.isFinite(end))throw Error('مبدأ و پایان را انتخاب کنید');
   q.set('start',start);q.set('end',end);q.set('mode',$('replayMode').value);
   state=await request('/research/replay?'+q,'POST');session=state.session;draw();$('replayStatus').textContent='آماده Play';
 }catch(e){$('replayStatus').textContent=e.message}finally{busy=false}}
 function schedule(){if(!running||!state||state.finished)return;timer=setTimeout(step,Math.max(30,state.next_delay*1000/Number($('replaySpeed').value)))}
 async function step(){if(busy||!session||state?.finished)return;busy=true;try{state=await request('/research/replay/'+session+'/step','POST');draw()}catch(e){pause();$('replayStatus').textContent=e.message}finally{busy=false;if(running)schedule()}}
 $('replayInit').onclick=init;$('replayPlay').onclick=()=>{if(!session||busy||state.finished||running)return;running=true;$('replayPlay').disabled=true;$('replayStatus').textContent='در حال بازپخش';schedule()};
 $('replayPause').onclick=()=>{pause();$('replayStatus').textContent='متوقف شده'};$('replayStep').onclick=()=>{pause();step()};
 $('replaySpeed').onchange=()=>{if(running&&!busy){clearTimeout(timer);schedule()}};
 $('replayPick').onclick=()=>{picking=true;$('replayStatus').textContent='روی یک کندل نمودار زنده کلیک کنید'};
 window.addEventListener('hpr-candle-selected',e=>{if(picking){$('replayStart').value=field(e.detail);picking=false;$('replayStatus').textContent='مبدأ انتخاب شد؛ بازه را آماده‌سازی کنید'}});
 $('replayExport').onclick=()=>{if(!state)return;let u=URL.createObjectURL(new Blob([JSON.stringify(state)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='hpr-replay.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};

 fetch('/research/status').then(r=>r.json()).then(s=>{if(s.last!=null){$('replayStart').value=field(Math.max(s.first,s.last-3600));$('replayEnd').value=field(s.last+60)}}).catch(()=>{});
 fetch('/research/samples').then(r=>r.json()).then(s=>{$('sampleStatus').textContent='مشاهدات ثبت‌شده: '+s.count+(s.first!=null?' | از '+stamp(s.first)+' UTC':'')}).catch(()=>{});
})();
