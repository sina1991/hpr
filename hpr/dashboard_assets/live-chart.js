(() => {
  const $=id=>document.getElementById(id),canvas=$('livePrice');
  let snapshot=null,busy=false,selected=null,geometry=null;
  const fmt=v=>Number(v).toFixed(2);
  const time=t=>new Date(t*1000).toISOString().slice(0,16).replace('T',' ');
  function draw(){
    if(!snapshot?.candles.length)return;
    const bars=snapshot.candles,w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h)return;
    const d=window.devicePixelRatio||1;canvas.width=w*d;canvas.height=h*d;
    const c=canvas.getContext('2d');c.scale(d,d);
    const right=76,top=18,bottom=28,pw=Math.max(1,w-right),ph=h-top-bottom;
    let low=Math.min(...bars.map(b=>b.low)),high=Math.max(...bars.map(b=>b.high));
    const pad=Math.max((high-low)*.07,.05);low-=pad;high+=pad;
    const y=v=>top+(high-v)/(high-low)*ph,step=pw/bars.length,x=i=>(i+.5)*step;
    geometry={step,pw,bars};
    c.font='11px system-ui';c.textAlign='left';c.textBaseline='middle';
    for(let i=0;i<=6;i++){let v=low+(high-low)*i/6;c.strokeStyle='#29374e';c.beginPath();c.moveTo(0,y(v));c.lineTo(pw,y(v));c.stroke();c.fillStyle='#a5b5cc';c.fillText(fmt(v),pw+5,y(v))}
    const index=new Map(bars.map((b,i)=>[b.time,i]));
    c.save();c.beginPath();c.rect(0,top,pw,ph);c.clip();
    if($('showGaps').checked)for(const e of snapshot.events){
      if(!e.qualified&&!$('showAllGaps').checked)continue;
      const i=index.get(e.third_time);if(i===undefined)continue;
      c.fillStyle=e.qualified?(e.direction==='bull'?'#16a34a44':'#dc262644'):'#94a3b844';
      c.fillRect(x(i)-2.5*step,y(e.gap_high),3*step,Math.max(2,y(e.gap_low)-y(e.gap_high)));
    }
    bars.forEach((b,i)=>{c.strokeStyle=c.fillStyle=b.close>=b.open?'#4ade80':'#fb7185';c.globalAlpha=b.is_open?.6:1;c.beginPath();c.moveTo(x(i),y(b.high));c.lineTo(x(i),y(b.low));c.stroke();c.fillRect(x(i)-step*.32,y(Math.max(b.open,b.close)),Math.max(1,step*.64),Math.max(1,Math.abs(y(b.open)-y(b.close))));c.globalAlpha=1});
    // Trade markers come only from an explicitly executed research snapshot.
    if($('showTrades').checked&&typeof report!=='undefined'&&report){
      for(const result of report.results)for(const trade of result.trades){
        for(const [stamp,price,kind] of [[trade.entry_time,trade.entry_price,'E'],[trade.exit_time,trade.exit_price,'X']]){
          const i=index.get(stamp);if(i===undefined)continue;
          c.fillStyle=result.strategy==='immediate'?'#60a5fa':'#fb923c';c.fillText(kind,x(i),y(price)-9);
        }
      }
    }
    if(selected!==null&&index.has(selected)){const i=index.get(selected);c.strokeStyle='#e2e8f0';c.setLineDash([3,3]);c.beginPath();c.moveTo(x(i),top);c.lineTo(x(i),top+ph);c.stroke();c.setLineDash([])}
    const last=bars.at(-1);c.strokeStyle='#60a5fa';c.setLineDash([4,4]);c.beginPath();c.moveTo(0,y(last.close));c.lineTo(pw,y(last.close));c.stroke();c.setLineDash([]);c.restore();
    c.fillStyle='#2563eb';c.fillRect(pw,y(last.close)-10,right,20);c.fillStyle='white';c.fillText(fmt(last.close),pw+5,y(last.close));
    const interval=Math.max(1,Math.ceil(bars.length/Math.max(2,Math.floor(pw/100))));
    for(let i=0;i<bars.length;i+=interval){c.fillStyle='#a5b5cc';c.fillText(time(bars[i].time).slice(11),Math.min(x(i),pw-42),h-12)}
    $('liveQuote').textContent=fmt(last.close)+' USD';
    if(selected!==null&&index.has(selected)){const b=bars[index.get(selected)];$('liveDetail').textContent=time(b.time)+' | O '+fmt(b.open)+' H '+fmt(b.high)+' L '+fmt(b.low)+' C '+fmt(b.close)+(b.is_open?' | OPEN':' | CLOSED')}
  }
  async function refresh(){
    if(busy)return;busy=true;
    try{
      const q=new URLSearchParams({limit:$('liveLimit').value,min_gap:document.querySelector('[name=min_gap]').value,body:document.querySelector('[name=body]').value,location:document.querySelector('[name=location]').value});
      const response=await fetch('/research/chart?'+q,{cache:'no-store'});
      if(!response.ok)throw Error('دریافت نمودار ناموفق بود');
      snapshot=await response.json();
      if(!snapshot.candles.length){$('liveState').textContent='داده موجود نیست';return}
      const last=snapshot.candles.at(-1),age=Math.max(0,Math.floor(Date.now()/1000-last.time-60));
      $('liveState').textContent=(age>180?'آخرین داده قدیمی است — ':'آخرین داده — ')+time(last.time)+' UTC'+(last.is_open?' · کندل باز':' · کندل بسته');
      draw();
    }catch(e){$('liveState').textContent=e.message+' — آخرین نمودار حفظ شد'}finally{busy=false}
  }
  canvas.addEventListener('click',e=>{if(!geometry)return;const i=Math.floor((e.clientX-canvas.getBoundingClientRect().left)/geometry.step);if(i>=0&&i<geometry.bars.length){selected=geometry.bars[i].time;draw()}});
  $('liveLimit').onchange=refresh;
  for(const id of ['showGaps','showAllGaps','showTrades'])$(id).onchange=draw;
  window.addEventListener('resize',draw);window.addEventListener('hpr-report',draw);
  refresh();setInterval(refresh,5000);
})();
