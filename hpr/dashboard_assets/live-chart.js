(() => {
  const $=id=>document.getElementById(id);
  let snapshot=null,busy=false;
  const time=t=>new Date(t*1000).toISOString().slice(0,16).replace('T',' ');
  const chart=HPRChart({onSelect:stamp=>window.dispatchEvent(new CustomEvent("hpr-candle-selected",{detail:stamp})),onLive:()=>refresh()});
  function draw(){if(snapshot)chart.setData({...snapshot,results:typeof report!=='undefined'&&report?report.results:[]})}
  async function refresh(){
    if(busy)return;busy=true;
    try{
      const q=new URLSearchParams({limit:1000,min_gap:document.querySelector('[name=min_gap]').value,body:document.querySelector('[name=body]').value,location:document.querySelector('[name=location]').value});
      const response=await fetch('/research/chart?'+q,{cache:'no-store'});
      if(!response.ok)throw Error('دریافت نمودار ناموفق بود');
      snapshot=await response.json();
      if(!snapshot.candles.length){$('liveState').textContent='داده موجود نیست';return}
      const last=snapshot.candles.at(-1),age=Math.max(0,Math.floor(Date.now()/1000-last.time-60));
      $('liveState').textContent=(age>180?'آخرین داده قدیمی است — ':'آخرین داده — ')+time(last.time)+' UTC'+(last.is_open?' · کندل باز':' · کندل بسته');
      draw();
    }catch(e){$('liveState').textContent=e.message+' — آخرین نمودار حفظ شد'}finally{busy=false}
  }
  window.addEventListener('hpr-report',draw);
  refresh();setInterval(refresh,5000);
})();
