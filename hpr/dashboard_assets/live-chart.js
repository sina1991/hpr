(() => {
  const $=id=>document.getElementById(id);
  let snapshot=null,busy=false,replaying=false;
  const time=t=>new Date(t*1000).toISOString().slice(0,16).replace('T',' ');
  const chart=HPRChart({onSelect:stamp=>window.dispatchEvent(new CustomEvent("hpr-candle-selected",{detail:stamp})),onLive:()=>{window.dispatchEvent(new Event("hpr-replay-exit"));replaying=false;draw(true);refresh()}});
  function draw(reset=false){if(snapshot&&!replaying)chart.setData({...snapshot,results:typeof report!=='undefined'&&report?report.results:[]},{reset:reset===true})}
  window.addEventListener("hpr-replay-frame",({detail})=>{
    const reset=detail.reset||!replaying;replaying=true;
    $("liveState").textContent="بازپخش";
    chart.setData(detail.snapshot,{reset});
    if(detail.focus!=null)chart.focus(detail.focus);
  });
  window.addEventListener("hpr-backtest-frame",({detail})=>{
    replaying=true;
    $("liveState").textContent="معاملات بک‌تست";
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
      if(!snapshot.candles.length){$('liveState').textContent='داده موجود نیست';return}
      const last=snapshot.candles.at(-1),age=Math.max(0,Math.floor(Date.now()/1000-last.time-60));
      $('liveState').textContent=(age>180?'آخرین داده قدیمی است — ':'آخرین داده — ')+time(last.time)+' UTC'+(last.is_open?' · کندل باز':' · کندل بسته');
      draw();
    }catch(e){if(!replaying)$('liveState').textContent=e.message+' — آخرین نمودار حفظ شد'}finally{busy=false}
  }
  window.addEventListener('hpr-report',draw);
  $('liveGapStrategy')?.addEventListener('change',refresh);
  window.addEventListener('hpr-strategy-settings-saved',refresh);
  refresh();setInterval(refresh,5000);
})();
