(() => {
 const $=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2);
 let session=null,state=null,running=false,timer=null,busy=false,picking=false;
 const stamp=x=>new Date(x*1000).toISOString().slice(0,19).replace('T',' ');
 const field=x=>new Date(x*1000).toISOString().slice(0,16);
 const parse=id=>Math.floor(Date.parse($(id).value+'Z')/1000);
 function pause(){running=false;clearTimeout(timer);timer=null;$('replayPlay').disabled=false}
 function draw(){
   if(!state)return;
   $('replayQuote').textContent=stamp(state.clock)+' UTC | '+fmt(state.price)+' USD';
   const bars=[...state.candles,...(state.partial?[state.partial]:[])].slice(-120);
   const c=$('replayChart'),w=c.clientWidth,h=c.clientHeight;if(w&&h&&bars.length){
     const d=devicePixelRatio||1;c.width=w*d;c.height=h*d;let ctx=c.getContext('2d');ctx.scale(d,d);
     let low=Math.min(...bars.map(b=>b.low)),high=Math.max(...bars.map(b=>b.high)),pad=Math.max(.05,(high-low)*.05);low-=pad;high+=pad;
     const pw=w-65,y=p=>15+(high-p)/(high-low)*(h-35),step=pw/bars.length;
     for(let i=0;i<5;i++){let v=low+(high-low)*i/4;ctx.strokeStyle='#29374e';ctx.beginPath();ctx.moveTo(0,y(v));ctx.lineTo(pw,y(v));ctx.stroke();ctx.fillStyle='#a5b5cc';ctx.fillText(fmt(v),pw+4,y(v))}
     const events=new Map(state.events.filter(e=>e.qualified).map(e=>[e.third_time,e]));
     bars.forEach((b,i)=>{let x=(i+.5)*step,e=events.get(b.time);if(e){ctx.fillStyle=e.direction==='bull'?'#16a34a44':'#dc262644';ctx.fillRect(x-2.5*step,y(e.gap_high),step*3,Math.max(2,y(e.gap_low)-y(e.gap_high)))}ctx.strokeStyle=ctx.fillStyle=b.close>=b.open?'#4ade80':'#fb7185';ctx.beginPath();ctx.moveTo(x,y(b.high));ctx.lineTo(x,y(b.low));ctx.stroke();ctx.fillRect(x-step*.3,y(Math.max(b.open,b.close)),Math.max(1,step*.6),Math.max(1,Math.abs(y(b.open)-y(b.close))))});
     const index=new Map(bars.map((b,i)=>[b.time,i]));
     for(const t of [...state.open_trades,...state.closed_trades]){
       for(const [at,p,label] of [[t.entry_time,t.entry_price,'E'],[t.exit_time,t.exit_price,'X']]){
         if(at==null)continue;let i=index.get(Math.floor(at/60)*60);if(i===undefined)continue;
         ctx.fillStyle=t.strategy==='immediate'?'#60a5fa':'#fb923c';ctx.fillText(label,(i+.5)*step,y(p)-8);
       }
     }
   }
   table('replayOpen',['روش','جهت','زمان ورود','قیمت ورود','PnL'],state.open_trades.map(t=>[t.strategy,t.direction===1?'Long':'Short',stamp(t.entry_time),fmt(t.entry_price),fmt(t.unrealized)]));
   table('replayClosed',['روش','جهت','ورود','خروج','سود'],state.closed_trades.map(t=>[t.strategy,t.direction===1?'Long':'Short',stamp(t.entry_time),stamp(t.exit_time),fmt(t.net_profit)]));
   if(state.finished){pause();$('replayStatus').textContent='پایان داده — موقعیت‌های باز حفظ می‌شوند'}
 }
 async function request(url,method){const r=await fetch(url,{method});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'درخواست نامعتبر');return j}
 async function init(){if(busy)return;pause();busy=true;try{
   if(session)await request('/research/replay/'+session,'DELETE');session=null;state=null;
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
 window.addEventListener('resize',draw);
 fetch('/research/status').then(r=>r.json()).then(s=>{if(s.last!=null){$('replayStart').value=field(Math.max(s.first,s.last-3600));$('replayEnd').value=field(s.last+60)}}).catch(()=>{});
 fetch('/research/samples').then(r=>r.json()).then(s=>{$('sampleStatus').textContent='مشاهدات ثبت‌شده: '+s.count+(s.first!=null?' | از '+stamp(s.first)+' UTC':'')}).catch(()=>{});
})();
