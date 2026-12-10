function researchParams(){
  const params=new URLSearchParams(new FormData(document.getElementById('form')));
  const strategies=selectedStrategies();
  if(!strategies)throw Error('حداقل یک استراتژی برای اجرا انتخاب کنید.');
  params.set('strategies',strategies);
  params.set('use_saved','true');
  return params;
}
let strategySettingsRevision=0;
const strategyControls = {immediate: "Immediate", pullback: "Pullback", immediate_25pip: "Immediate25"};
const strategyLabel=mode=>({immediate:'Immediate',pullback:'Pullback',immediate_25pip:'Immediate · Pip SL'})[mode]??mode;
const strategyColors = {immediate: "#60a5fa", pullback: "#fb923c", immediate_25pip: "#c084fc"};
function selectedStrategies(){return Object.keys(strategyControls).filter(mode=>document.getElementById("exec"+strategyControls[mode]).checked).join(",")}

const $=id=>document.getElementById(id);let report=null,offset=0,timer=null,busy=false,eventLimit=100,tradeLimit=100,liveMode=false;
const num=x=>x==null?'—':Number(x).toLocaleString('en-US',{maximumFractionDigits:3});
const dt=x=>new Date(x*1000).toISOString().slice(0,16).replace('T',' ');
const iso=x=>new Date(x*1000).toISOString().slice(0,16);
function table(id,headers,rows){const t=$(id);t.replaceChildren();let h=t.createTHead().insertRow();headers.forEach(v=>{let c=document.createElement('th');c.textContent=v;h.append(c)});let b=t.createTBody();rows.forEach(row=>{let r=b.insertRow();row.forEach(v=>r.insertCell().textContent=v)})}
async function status(){try{let r=await fetch('research/status');if(!r.ok)throw Error('دیتابیس در دسترس نیست');let s=await r.json();$('status').textContent=s.count+' کندل بسته‌شده';if(s.count){if(!$('start').value)$('start').value=iso(Math.max(s.first,s.last-3600));if(!$('end').value)$('end').value=iso(s.last);}}catch(e){$('status').textContent=e.message}}
function backtestSourceAvailable(){
  if($('replayMode').value!=='samples')return true;
  $('message').textContent='برای Backtest یا شبیه‌سازی، M1 یا منبع ترکیبی را انتخاب کنید.';
  return false;
}
async function execute(live){if(busy)return;if(!$('form').reportValidity()||!backtestSourceAvailable())return;busy=true;$('run').disabled=true;try{let q=researchParams();q.set('start',Math.floor(Date.parse($('start').value+'Z')/1000));if($('end').value&&!live)q.set('end',Math.floor(Date.parse($('end').value+'Z')/1000));q.set('live',live);q.set('mode',$('replayMode').value==='m1'?'m1':'hybrid');let r=await fetch('research/run?'+q);let x=await r.json();if(!r.ok)throw Error(typeof x.detail==='string'?x.detail:'پارامتر نامعتبر');report=x;offset=Math.max(0,x.candles.length-120);draw();if(!live)showBacktestChart();$('message').textContent='آخرین کندل: '+dt(x.candles.at(-1).time)+' UTC'+(x.results.some(r=>r.order_history?.some(o=>o.rejection))?' · بعضی سفارش‌ها به‌دلیل سطح نامعتبر TP/SL رد شدند.':'');$('download').disabled=false}catch(e){$('message').textContent=e.message}finally{busy=false;$('run').disabled=liveMode}}
function chart(id){let c=$(id),w=c.clientWidth||600,h=320,d=devicePixelRatio||1;c.width=w*d;c.height=h*d;let ctx=c.getContext('2d');ctx.scale(d,d);return {ctx,w,h}}
function price(){if(!report)return;let a=report.candles.slice(offset,offset+120),{ctx,w,h}=chart('price');let lo=Math.min(...a.map(b=>b.low)),hi=Math.max(...a.map(b=>b.high)),span=hi-lo||1;let y=v=>15+(hi-v)/span*(h-40),step=(w-62)/a.length;ctx.font='12px sans-serif';ctx.fillStyle='#a5b5cc';for(let i=0;i<5;i++){let v=lo+span*i/4;ctx.fillText(num(v),w-57,y(v));ctx.strokeStyle='#29374e';ctx.beginPath();ctx.moveTo(0,y(v));ctx.lineTo(w-62,y(v));ctx.stroke()}let by=new Map(report.scan.events.filter(e=>e.qualified).map(e=>[e.third_time,e]));a.forEach((b,i)=>{let x=(i+.5)*step,e=by.get(b.time);if(e){ctx.fillStyle=e.direction==='bull'?'#166534':'#991b1b';ctx.fillRect(Math.max(0,x-step*2.5),y(e.gap_high),step*3,Math.max(2,y(e.gap_low)-y(e.gap_high)))}ctx.strokeStyle=ctx.fillStyle=b.close>=b.open?'#4ade80':'#fb7185';ctx.beginPath();ctx.moveTo(x,y(b.high));ctx.lineTo(x,y(b.low));ctx.stroke();ctx.fillRect(x-step*.3,y(Math.max(b.open,b.close)),Math.max(1,step*.6),Math.max(1,Math.abs(y(b.open)-y(b.close))))});$('range').textContent=dt(a[0].time)+' — '+dt(a.at(-1).time)+' UTC'}
function equity(){let {ctx,w,h}=chart('equity'),series=report.results.map(r=>r.equity_curve),lo=Infinity,hi=-Infinity;series.forEach(s=>s.forEach(p=>{lo=Math.min(lo,p.equity);hi=Math.max(hi,p.equity)}));series.forEach((s,j)=>{ctx.strokeStyle=strategyColors[report.results[j].strategy];ctx.beginPath();s.forEach((p,i)=>{let x=10+i*(w-20)/Math.max(1,s.length-1),y=15+(hi-p.equity)/(hi-lo||1)*(h-30);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()});ctx.fillStyle='#a5b5cc';ctx.fillText(num(hi),10,12);ctx.fillText(num(lo),10,h-5)}
function draw(){let s=report.scan;$('stats').replaceChildren();[['کندل',s.candles],['P-Gap',s.gaps],['اسپایک معتبر',s.qualified_spikes],['وقفه داده',s.discontinuities]].forEach(([k,v])=>{let d=document.createElement('div');d.className='stat';d.textContent=k;let b=document.createElement('b');b.textContent=num(v);d.append(b);$('stats').append(d)});table('comparison',['روش','P-Gap معتبر','معاملات','سود خالص ($)','درصد برد','Profit Factor','Drawdown ($)','موقعیت باز'],report.results.map(r=>[r.strategy,num(r.qualified_spikes),r.metrics.trades,num(r.metrics.net_profit),num(r.metrics.win_rate),num(r.metrics.profit_factor),num(r.metrics.max_drawdown),r.open_position?.side||'—']));let events=s.events.slice(0,eventLimit);table('events',['زمان UTC','جهت','کف','سقف','اندازه','استراتژی‌های دارای سیگنال'],events.map(e=>[dt(e.confirmed_at),e.direction,num(e.gap_low),num(e.gap_high),num(e.gap_size),e.qualified_strategies?.map(strategyLabel).join('، ')||'—']));Array.from($('events').tBodies[0].rows).forEach((r,i)=>{r.tabIndex=0;let go=()=>{offset=Math.max(0,report.candles.findIndex(b=>b.time===events[i].third_time)-60);price()};r.onclick=go;r.onkeydown=e=>{if(e.key==='Enter')go()}});drawBacktestTrades();price();equity();window.dispatchEvent(new Event("hpr-report"))}
function showBacktestChart(trade=null){
  window.dispatchEvent(new Event('hpr-replay-exit'));
  $('showTrades').checked=true;
  const results=trade?[{strategy:trade.strategy,trades:[trade]}]:report.results;
  const events=trade?report.scan.events.map(event=>({...event,qualified:event.qualified_strategies?.includes(trade.strategy)??event.qualified})):report.scan.events;
  const snapshot={candles:report.candles,events,results,levels:trade?[trade]:[]};
  const focus=trade?.entry_time??results.flatMap(result=>result.trades).reduce((latest,item)=>Math.max(latest,item.entry_time),-Infinity);
  window.dispatchEvent(new CustomEvent('hpr-backtest-frame',{detail:{snapshot,focus}}));
  if(trade)$('livePrice').scrollIntoView({block:'center'});
}

function drawBacktestTrades(){
  const trades=report.results.flatMap(result=>result.trades).slice(0,tradeLimit);
  table('trades',['کد','روش','جهت','ورود UTC','خروج UTC','مبنای خروج','سود ($)','نمودار'],
    trades.map(t=>[t.trade_ref??t.id,t.strategy,t.side,dt(t.entry_time),dt(t.exit_time),
      t.exit_ambiguous?'M1 · ترتیب نامعلوم':({sample_10s:'10s',m1_range:'سایه M1',observed:'قیمت مشاهده‌شده'})[t.exit_evidence]??'—',num(t.net_profit),'']));
  Array.from($('trades').tBodies[0].rows).forEach((row,index)=>{
    const button=document.createElement('button');
    button.type='button';
    button.textContent='نمایش روی چارت';
    button.onclick=()=>showBacktestChart(trades[index]);
    row.cells[row.cells.length-1].append(button);
  });
}
$('form').onsubmit=e=>{e.preventDefault();execute(false)};$('live').onclick=()=>{if(!$('form').reportValidity()||!backtestSourceAvailable())return;liveMode=true;$('live').disabled=true;$('stop').disabled=false;execute(true);timer=setInterval(()=>execute(true),10000)};$('stop').onclick=()=>{clearInterval(timer);liveMode=false;$('run').disabled=false;$('live').disabled=false;$('stop').disabled=true};$('prev').onclick=()=>{offset=Math.max(0,offset-120);price()};$('next').onclick=()=>{if(report)offset=Math.min(Math.max(0,report.candles.length-120),offset+120);price()};$('moreEvents').onclick=()=>{eventLimit+=100;if(report)draw()};$('moreTrades').onclick=()=>{tradeLimit+=100;if(report)draw()};$('download').onclick=()=>{if(!report)return;let u=URL.createObjectURL(new Blob([JSON.stringify(report)],{type:'application/json'})),a=document.createElement('a');a.href=u;a.download='hpr-research.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};window.addEventListener('resize',()=>{if(report){price();equity();window.dispatchEvent(new Event("hpr-report"))}});status();


const strategyFieldLabels={
  reward:['هدف R',.000001], tp_price:['حد سود مستقیم · TP',.000001,true],
  sl_price:['حد ضرر مستقیم · SL',.000001,true], sl_buffer:['فاصلهٔ SL از C1 (دلار)',0],
  min_gap:['حداقل فاصلهٔ Gap (دلار)',0], body:['حداقل نسبت بدنه',0],
  location:['حداقل موقعیت Close',0], capital:['سرمایهٔ شبیه‌سازی (دلار)',.01],
  quantity:['حجم (اونس)',.001], spread:['Spread',0],
  slippage:['Slippage',0], commission:['Commission',0],
  wait:['حداکثر انتظار (کندل)',1], pip_size:['اندازهٔ یک پیپ (دلار)',.000001],
  stop_pips:['فاصلهٔ حد ضرر (پیپ)',.000001],
};
const strategyFieldOrder={
  immediate:['sl_buffer','sl_price','reward','tp_price'],
  pullback:['wait','sl_buffer','sl_price','reward','tp_price'],
  immediate_25pip:['stop_pips','pip_size','reward','tp_price'],
};
const editor=$('strategyEditor'),editorMode=$('strategyEditorMode'),editorFields=$('strategyEditorFields');
const saveStrategy=$('saveStrategy'),editorStatus=$('strategyEditorStatus');
const strategyEndpoint=mode=>'research/strategy-settings/'+encodeURIComponent(mode);
let editorLoad=0;

function showStrategyFields(mode, values){
  const sections=[
    ['تشخیص P-Gap',['min_gap','body','location']],
    ['ورود، حد ضرر و حد سود',strategyFieldOrder[mode]],
    ['حجم و هزینه‌های این استراتژی',['capital','quantity','spread','slippage','commission']],
  ];
  editorFields.replaceChildren(...sections.map(([title,names])=>{
    const group=document.createElement('fieldset');
    const legend=document.createElement('legend');
    const grid=document.createElement('div');
    legend.textContent=title;
    grid.className='settings-grid';
    for(const name of names){
      const [caption,min,optional]=strategyFieldLabels[name];
      const label=document.createElement('label');
      const input=document.createElement('input');
      label.textContent=caption;
      input.name=name;
      input.type='number';
      input.min=min;
      input.step=name==='wait'?'1':'any';
      if(name==='body'||name==='location')input.max='1';
      input.required=!optional;
      input.placeholder=optional?'خودکار':'';
      input.value=values[name]??'';
      label.append(input);
      grid.append(label);
    }
    group.append(legend,grid);
    return group;
  }));
}

async function loadStrategyEditor(){
  const mode=editorMode.value, load=++editorLoad;
  saveStrategy.disabled=true;
  editorFields.replaceChildren();
  editorStatus.textContent='در حال خواندن تنظیمات…';
  try{
    const response=await fetch(strategyEndpoint(mode),{cache:'no-store'});
    if(!response.ok)throw Error('خواندن تنظیمات ناموفق بود');
    const values=await response.json();
    if(load!==editorLoad)return;
    showStrategyFields(mode,values);
    saveStrategy.disabled=false;
    editorStatus.textContent='';
  }catch(error){if(load===editorLoad)editorStatus.textContent=error.message}
}

editorMode.addEventListener('change',loadStrategyEditor);
editor.addEventListener('submit',async event=>{
  event.preventDefault();
  const mode=editorMode.value;
  const values=Object.fromEntries([...new FormData(editor)].map(([key,value])=>[key,value===''?null:Number(value)]));
  saveStrategy.disabled=editorMode.disabled=true;
  try{
    const response=await fetch(strategyEndpoint(mode),{
      method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(values),
    });
    if(!response.ok)throw Error('ذخیره ناموفق بود. مقادیر فرم یا وضعیت سرور را بررسی کنید.');
    strategySettingsRevision++;
    window.dispatchEvent(new Event("hpr-strategy-settings-saved"));
    editorStatus.textContent='ذخیره شد. اجرای بعدی از این تنظیمات استفاده می‌کند.';
  }catch(error){editorStatus.textContent=error.message}
  finally{saveStrategy.disabled=editorMode.disabled=false;}
});
loadStrategyEditor();
