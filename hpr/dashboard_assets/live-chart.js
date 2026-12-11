(() => {
  const $=id=>document.getElementById(id);
  let snapshot=null,busy=false,replaying=false;
  function setChartState(label, stamp=null){
    const status=$('liveState'),text=$('liveStateLabel'),clock=$('liveCandleTime');
    if(!text||!clock){status.textContent=label;return;}
    text.textContent=label;
    clock.hidden=stamp===null;
    if(stamp===null){
      clock.removeAttribute('datetime');
      clock.textContent='';
      status.removeAttribute('title');
      return;
    }
    const iso=new Date(stamp*1000).toISOString();
    clock.dateTime=iso;
    clock.textContent=iso.slice(11,16)+' UTC';
    status.title=iso.slice(0,16).replace('T',' ')+' UTC · '+label;
  }
  $('chartTF').addEventListener('change',()=>{
    const minutes=Number($('chartTF').value);
    if($('liveTimeframe'))$('liveTimeframe').textContent=minutes===60?'H1':'M'+minutes;
  });
  const chart=HPRChart({onSelect:stamp=>window.dispatchEvent(new CustomEvent("hpr-candle-selected",{detail:stamp})),onLive:()=>{window.dispatchEvent(new Event("hpr-replay-exit"));replaying=false;draw(true);refresh()}});
  function draw(reset=false){if(snapshot&&!replaying)chart.setData({...snapshot,results:typeof report!=='undefined'&&report?report.results:[]},{reset:reset===true})}
  window.addEventListener("hpr-replay-frame",({detail})=>{
    const reset=detail.reset||!replaying;replaying=true;
    setChartState("بازپخش");
    chart.setData(detail.snapshot,{reset});
    if(detail.focus!=null)chart.focus(detail.focus);
  });
  window.addEventListener("hpr-backtest-frame",({detail})=>{
    replaying=true;
    setChartState("معاملات بک‌تست");
    chart.setData(detail.snapshot,{reset:true});
    if(Number.isFinite(detail.focus))chart.focus(detail.focus);
  });
  async function refresh(){
    if(busy||replaying)return;busy=true;
    try{
      const q=new URLSearchParams({limit:1000,strategy:$('liveGapStrategy')?.value??'immediate'});
      const response=await fetch('research/chart?'+q,{cache:'no-store'});
      if(!response.ok)throw Error('دریافت نمودار ناموفق بود');
      snapshot=await response.json();
      if(replaying)return;
      if(!snapshot.candles.length){setChartState('داده موجود نیست');draw();return}
      const last=snapshot.candles.at(-1),age=Math.max(0,Math.floor(Date.now()/1000-last.time-60));
      setChartState((last.is_open?'کندل باز':'کندل بسته')+(age>180?' · قدیمی':'')+(snapshot.vwap?.session_complete_so_far===false?' · دادهٔ VWAP ناقص است':''),last.time);
      draw();
    }catch(e){if(!replaying)setChartState('خطای دریافت داده')}finally{busy=false}
  }
  window.addEventListener('hpr-report',draw);
  $('liveGapStrategy')?.addEventListener('change',refresh);
  window.addEventListener('hpr-strategy-settings-saved',refresh);
  window.addEventListener('hpr-historical-loaded',()=>{replaying=false;refresh()});
  refresh();
  if(!document.body?.dataset?.historical)setInterval(refresh,5000);
})();
