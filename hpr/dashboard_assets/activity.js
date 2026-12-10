(() => {
  const table = document.getElementById('teamActivity');
  const chart = document.getElementById('publicMarket');
  const status = document.getElementById(table ? 'teamActivityState' : 'publicMarketState');
  if (!status) return;
  const labels = {active:'فعال',idle:'بدون پیشرفت اخیر',finished:'پایان‌یافته',stopped:'متوقف',failed:'ناموفق'};
  const utc = stamp => stamp == null ? '—' : new Date(stamp * 1000).toISOString().slice(0,19).replace('T',' ') + ' UTC';
  let busy = false;
  function renderBars(bars) {
    if (!bars.length) { status.textContent='داده موجود نیست'; return; }
    const width=chart.clientWidth||600, height=300, scale=devicePixelRatio||1;
    chart.width=width*scale; chart.height=height*scale;
    const ctx=chart.getContext('2d');
    ctx.scale(scale,scale);
    const low=Math.min(...bars.map(bar=>bar.low)), high=Math.max(...bars.map(bar=>bar.high));
    const y=price=>height-12-(price-low)/(high-low||1)*(height-24);
    const gap=width/bars.length;
    bars.forEach((bar,index)=>{
      const x=(index+.5)*gap;
      ctx.strokeStyle=ctx.fillStyle=bar.close>=bar.open?'#4ade80':'#fb7185';
      ctx.beginPath(); ctx.moveTo(x,y(bar.high)); ctx.lineTo(x,y(bar.low)); ctx.stroke();
      ctx.fillRect(x-gap*.3,y(Math.max(bar.open,bar.close)),gap*.6,Math.max(1,Math.abs(y(bar.open)-y(bar.close))));
    });
    const last=bars.at(-1);
    status.textContent=last.close.toFixed(document.body.dataset.symbol==='EURUSD'?6:2)+' USD · '+utc(last.time);
  }
  async function refresh() {
    if (busy) return;
    busy=true;
    try {
      const response=await fetch(table?'research/activity':'watch/market',{cache:'no-store'});
      if (!response.ok) throw Error('دریافت اطلاعات ناموفق بود');
      const data=await response.json();
      if (chart) return renderBars(data.candles);
      const body=table.tBodies[0];
      body.replaceChildren();
      for (const item of data.activity) {
        const row=body.insertRow();
        for(const value of [item.operator||'محلی',item.kind,labels[item.status],utc(item.clock),
                            item.open,item.closed,item.pending,utc(item.updated_at)]) {
          row.insertCell().textContent=value;
        }
      }
      status.textContent=data.activity.length?'':'هنوز فعالیتی ثبت نشده است.';
    } catch (error) { status.textContent=error.message; }
    finally { busy=false; }
  }
  refresh();
  setInterval(refresh,3000);
})();
