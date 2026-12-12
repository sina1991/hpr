window.HPRChart = function createChart({ids={}, onSelect=()=>{}, onLive=()=>{}, maxBars=1000}={}) {
  const $=id=>document.getElementById(ids[id]||id),canvas=$('livePrice'),shifter=$('chartShifter');
  const shiftToggle=$('chartShift'), crossToggle=$('chartCrosshair'), measureOutput=$('chartMeasure'),autoScale=$('chartAutoScale');
  const rangeOutput=$('chartRange'),rangeStart=$('chartRangeStart'),rangeEnd=$('chartRangeEnd');
  let snapshot=null,busy=false,selected=null,geometry=null,viewCount=240,back=0,cross=null,drag=null,levels=[],drawing=false,measure=null,priceRange=null,scaleDrag=null,suppressClick=false;
  const euro=document.body?.dataset.symbol==='EURUSD';
  const precision=euro?6:2, detailPrecision=euro?6:3;
  const fmt=v=>Number(v).toFixed(precision);
  const time=t=>new Date(t*1000).toISOString().slice(0,16).replace('T',' ');
  function showVisibleRange(bars){
    if(!rangeOutput)return;
    rangeOutput.hidden=!bars.length;
    if(!bars.length)return;
    for(const [output,bar] of [[rangeStart,bars[0]],[rangeEnd,bars.at(-1)]]){
      const stamp=new Date(bar.time*1000).toISOString();
      if(output.dateTime===stamp)continue;
      output.dateTime=stamp;
      output.textContent=stamp.slice(0,16).replace('T',' ');
    }
  }
  function drawTimeAxis(c,bars,x,width,axisTop){
    c.save();
    c.font='12px ui-monospace, monospace';
    c.textAlign='center';
    const dateWidth=c.measureText('0000-00-00').width;
    const spacing=dateWidth+18;
    const center=i=>Math.max(dateWidth/2+3,Math.min(width-dateWidth/2-3,x(i)));
    const day=i=>Math.floor(bars[i].time/86400);
    const ticks=[0];
    const addTick=i=>{
      if(ticks.every(j=>Math.abs(center(i)-center(j))>=spacing))ticks.push(i);
    };
    for(let i=1;i<bars.length;i++)if(day(i)!==day(i-1))addTick(i);
    const interval=Math.max(1,Math.ceil(spacing/(width/bars.length)));
    for(let i=interval;i<bars.length;i+=interval)addTick(i);
    ticks.sort((a,b)=>a-b);
    let previousDay;
    for(const i of ticks){
      const label=time(bars[i].time);
      c.fillStyle='#7488a6';
      c.fillRect(x(i),axisTop,1,5);
      c.fillStyle='#e2e8f0';
      c.fillText(label.slice(11),center(i),axisTop+14);
      if(day(i)!==previousDay){
        c.fillStyle='#a5b5cc';
        c.fillText(label.slice(0,10),center(i),axisTop+31);
        previousDay=day(i);
      }
    }
    c.restore();
  }
  function aggregate(rows,minutes){
    if(minutes===1)return rows;
    const result=[];
    for(const b of rows){
      const t=Math.floor(b.time/(minutes*60))*minutes*60,last=result.at(-1);
      if(last&&last.time===t){last.high=Math.max(last.high,b.high);last.low=Math.min(last.low,b.low);last.close=b.close;last.is_open=b.is_open||b.time+60<t+minutes*60}
      else result.push({...b,time:t,is_open:b.is_open||b.time+60<t+minutes*60});
    }
    return result;
  }
  function draw(){
    if(!snapshot?.candles.length)return;
    const tf=Number($('chartTF').value),all=aggregate(snapshot.candles,tf);
    const maxBack=Math.max(0,all.length-viewCount);
    back=Math.max(0,Math.min(back,maxBack));
    shifter.max=String(maxBack);
    shifter.value=String(maxBack-back);
    shifter.disabled=maxBack===0;
    const end=all.length-back,start=Math.max(0,end-viewCount),bars=all.slice(start,end),w=canvas.clientWidth,h=canvas.clientHeight;
    if(!bars.length)return;
    if(!w||!h)return;
    const d=window.devicePixelRatio||1;canvas.width=w*d;canvas.height=h*d;
    const c=canvas.getContext('2d');c.scale(d,d);
    const right=76,top=18,bottom=43,pw=Math.max(1,w-right),ph=h-top-bottom;
    let low=Math.min(...bars.map(b=>b.low)),high=Math.max(...bars.map(b=>b.high));
    if($('showTrades').checked)for(const t of snapshot.levels||[])for(const p of [t.entry_price??t.requested_price,t.sl,t.tp])if(Number.isFinite(p)){low=Math.min(low,p);high=Math.max(high,p)}
    const pad=Math.max((high-low)*.07,euro?.00005:.05);low-=pad;high+=pad;
    if(priceRange)({low,high}=priceRange);
    const candleWidth=shiftToggle?.checked&&back===0?pw/2:pw;
    const y=v=>top+(high-v)/(high-low)*ph,step=candleWidth/bars.length,x=i=>(i+.5)*step;
    geometry={step,pw,candleWidth,tf,bars,all:all.length,start,maxBack,low,high,top,ph};
    c.font='11px system-ui';c.textAlign='left';c.textBaseline='middle';
    for(let i=0;i<=6;i++){let v=low+(high-low)*i/6;c.strokeStyle='#29374e';c.beginPath();c.moveTo(0,y(v));c.lineTo(pw,y(v));c.stroke();c.fillStyle='#a5b5cc';c.fillText(fmt(v),pw+5,y(v))}
    const index=new Map(bars.map((b,i)=>[b.time,i]));
    c.save();c.beginPath();c.rect(0,top,pw,ph);c.clip();
    if($('showGaps').checked)for(const e of snapshot.events){
      if(!e.qualified&&!$('showAllGaps').checked)continue;
      const i=index.get(Math.floor(e.third_time/(tf*60))*tf*60);if(i===undefined)continue;
      if(e.kind==='moving_average_pullback'){
        const pullback=index.get(Math.floor(e.pullback_time/(tf*60))*tf*60);
        c.strokeStyle=strategyColors[e.kind];
        if(pullback!==undefined){
          c.beginPath();c.moveTo(x(pullback),y(e.pullback_ema));
          c.lineTo(x(i),y(e.ema));c.stroke();
          c.beginPath();c.arc(x(pullback),y(e.pullback_ema),4,0,Math.PI*2);c.stroke();
        }
        c.beginPath();c.arc(x(i),y(e.confirmation_close),4,0,Math.PI*2);c.stroke();
        continue;
      }
      if(e.swing_time!=null){
        const swing=index.get(Math.floor(e.swing_time/(tf*60))*tf*60);
        c.strokeStyle=strategyColors[e.kind];
        c.beginPath();c.moveTo(swing===undefined?0:x(swing),y(e.swing_price));
        c.lineTo(x(i),y(e.reference_end_price??e.swing_price));c.stroke();
        if(e.breakout_time!=null){
          const breakout=index.get(Math.floor(e.breakout_time/(tf*60))*tf*60);
          if(breakout!==undefined){
            c.beginPath();c.arc(x(breakout),y(e.swing_price),4,0,Math.PI*2);c.stroke();
          }
        }
        c.beginPath();c.arc(x(i),y(e.confirmation_close),4,0,Math.PI*2);c.stroke();
        continue;
      }
      if(e.range_start!=null){
        const rangeStart=Math.floor(e.range_start/(tf*60))*tf*60;
        const first=bars.findIndex(bar=>bar.time>=rangeStart);
        if(first<0)continue;
        c.fillStyle='#f6c76826';
        const breakoutTime=Math.floor((e.breakout_time??e.third_time)/(tf*60))*tf*60;
        const breakoutIndex=index.get(breakoutTime);
        const left=x(first)-step/2;
        const end=e.range_end==null?breakoutIndex:bars.findIndex(bar=>bar.time+tf*60>e.range_end);
        const width=((end==null||end<0?first:end)-first)*step;
        const top=y(e.range_high), height=Math.max(2,y(e.range_low)-top);
        if(width>0)c.fillRect(left,top,width,height);
        const breakoutBullish=(e.direction==='bull')!==(e.kind==='failed_breakout');
        const level=y(breakoutBullish?e.range_high:e.range_low);
        c.strokeStyle=strategyColors[e.kind]??'#f6c768';
        if(e.breakout_time!=null){
          c.beginPath();c.moveTo(breakoutIndex===undefined?0:x(breakoutIndex),level);
          c.lineTo(x(i),level);c.stroke();
          if(breakoutIndex!==undefined){
            c.beginPath();c.arc(x(breakoutIndex),level,4,0,Math.PI*2);c.stroke();
          }
        }
        const signalPrice=e.confirmation_close??e.retest_price;
        c.beginPath();c.arc(x(i),signalPrice==null?level:y(signalPrice),4,0,Math.PI*2);c.stroke();
        continue;
      }
      c.fillStyle=e.qualified?(e.direction==='bull'?'#16a34a44':'#dc262644'):'#94a3b844';
      c.fillRect(x(i)-(tf===1?2.5:.5)*step,y(e.gap_high),(tf===1?3:1)*step,Math.max(2,y(e.gap_low)-y(e.gap_high)));
    }
    const kind=$('chartType').value;
    if(kind==='line'){
      c.strokeStyle='#60a5fa';c.beginPath();bars.forEach((b,i)=>i?c.lineTo(x(i),y(b.close)):c.moveTo(x(i),y(b.close)));c.stroke();
    }else bars.forEach((b,i)=>{c.strokeStyle=c.fillStyle=b.close>=b.open?'#4ade80':'#fb7185';c.globalAlpha=b.is_open?.6:1;c.beginPath();c.moveTo(x(i),y(b.high));c.lineTo(x(i),y(b.low));c.stroke();if(kind==='ohlc'){c.beginPath();c.moveTo(x(i)-step*.35,y(b.open));c.lineTo(x(i),y(b.open));c.moveTo(x(i),y(b.close));c.lineTo(x(i)+step*.35,y(b.close));c.stroke()}else c.fillRect(x(i)-step*.32,y(Math.max(b.open,b.close)),Math.max(1,step*.64),Math.max(1,Math.abs(y(b.open)-y(b.close))));c.globalAlpha=1});
    if($('showSMA').checked){
      c.strokeStyle='#facc15';c.beginPath();let started=false;
      bars.forEach((b,i)=>{let j=start+i;if(j<19)return;let v=all.slice(j-19,j+1).reduce((sum,b)=>sum+b.close,0)/20;started?c.lineTo(x(i),y(v)):c.moveTo(x(i),y(v));started=true});c.stroke();
    }
    for(const level of levels){if(level<low||level>high)continue;c.strokeStyle='#facc15';c.setLineDash([5,3]);c.beginPath();c.moveTo(0,y(level));c.lineTo(pw,y(level));c.stroke();c.setLineDash([]);c.fillStyle='#facc15';c.fillText(fmt(level),5,y(level)-8)}
    // Trade markers come only from an explicitly executed research snapshot.
    if($('showTrades').checked){
      for(const result of (snapshot.results||[]))for(const trade of result.trades){
        for(const [stamp,price,kind] of [[trade.entry_evidence==='m1_range'?trade.entry_time-1:trade.entry_time,trade.entry_price,'E'],[trade.exit_evidence==='m1_range'?trade.exit_time-1:trade.exit_time,trade.exit_price,'X']]){
          if(stamp==null||price==null)continue;
          const bucket=Math.floor(stamp/(tf*60))*tf*60;
          const i=index.get(bucket)??(stamp===bucket ? index.get(bucket-tf*60) : undefined);
          if(i===undefined)continue;
          c.fillStyle=strategyColors[result.strategy]||'#e2e8f0';const py=Math.max(top+12,Math.min(top+ph-10,y(price)));
          c.beginPath();c.arc(x(i),py,4,0,Math.PI*2);c.fill();c.strokeStyle='#101827';c.stroke();
          c.fillText(trade.trade_ref?kind+' '+trade.trade_ref:kind,x(i)+5,Math.max(top+10,py-9));
        }
      }
    }
    if(selected!==null&&index.has(selected)){const i=index.get(selected);c.strokeStyle='#e2e8f0';c.setLineDash([3,3]);c.beginPath();c.moveTo(x(i),top);c.lineTo(x(i),top+ph);c.stroke();c.setLineDash([])}
    if($('showTrades').checked)for(const t of (snapshot.levels||[])){
      for(const [label,price,color] of [['ENTRY',t.entry_price??t.requested_price,'#60a5fa'],['SL',t.sl,'#fb7185'],['TP',t.tp,'#4ade80']]){
        if(price==null||price<low||price>high)continue;
        const lineColor=$('color'+label)?.value||color,dash=$('dash'+label)?.value;
        c.strokeStyle=lineColor;c.lineWidth=Math.max(1,Math.min(5,Number($('width'+label)?.value)||1));c.setLineDash(dash==='solid'?[]:dash==='dot'?[1,3]:[4,4]);c.beginPath();c.moveTo(0,y(price));c.lineTo(pw,y(price));c.stroke();c.setLineDash([]);c.lineWidth=1;c.fillStyle=lineColor;c.fillText((t.trade_ref??t.strategy)+' '+label+' '+fmt(price),8,y(price)-8);
      }
    }
    const last=snapshot.candles.at(-1);
    const lineVisible=document.getElementById('showPriceLine')?.checked??true;
    const lineColor=document.getElementById('priceLineColor')?.value||'#60a5fa';
    const dash=document.getElementById('priceLineDash')?.value;
    if(lineVisible){
      c.strokeStyle=lineColor;
      c.lineWidth=Math.max(1,Math.min(5,Number(document.getElementById('priceLineWidth')?.value)||1));
      c.setLineDash(dash==='solid'?[]:dash==='dot'?[1,3]:[4,4]);
      c.beginPath();c.moveTo(0,y(last.close));c.lineTo(pw,y(last.close));c.stroke();
    }
    c.restore();
    if(lineVisible&&last.close>=low&&last.close<=high){
      c.fillStyle=lineColor;c.fillRect(pw,y(last.close)-10,right,20);
      const rgb=lineColor.slice(1).match(/../g).map(x=>parseInt(x,16));
      c.fillStyle=(rgb[0]*299+rgb[1]*587+rgb[2]*114)>150000?'#101827':'white';
      c.fillText(fmt(last.close),pw+5,y(last.close));
    }
    drawTimeAxis(c,bars,x,candleWidth,h-bottom);
    showVisibleRange(bars);
    if(cross){
      const point=chartPoint(cross);
      if(point){
        const {price,stamp}=point;
        c.strokeStyle='#94a3b8';c.setLineDash([3,3]);c.beginPath();
        c.moveTo(cross.x,top);c.lineTo(cross.x,top+ph);
        c.moveTo(0,cross.y);c.lineTo(pw,cross.y);c.stroke();c.setLineDash([]);
        c.fillStyle='#334155';c.fillRect(pw,cross.y-9,right,18);
        c.fillStyle='white';c.fillText(price.toFixed(detailPrecision),pw+4,cross.y);
        if(crossToggle?.checked){
          const label=time(stamp)+' UTC',width=c.measureText(label).width+10;
          const left=Math.max(0,Math.min(pw-width,cross.x-width/2));
          c.fillStyle='#334155';c.fillRect(left,h-39,width,19);
          c.fillStyle='white';c.fillText(label,left+5,h-29);
        }
        if(point.index<bars.length)selected=bars[point.index].time;
      }
    }
    if(measure){
      const a=measure.start,b=measure.end;
      const position=point=>{
        const i=bars.findIndex(bar=>bar.time===point.stamp);
        const future=(point.stamp-bars.at(-1).time)/(tf*60);
        if(i>=0)return (i+point.offset)*step;
        if(future>0)return (bars.length-1+future+point.offset)*step;
        return null;
      };
      const from=position(a),to=position(b);
      if(from!==null&&to!==null){
        const yEnd=y(b.price);
        c.save();c.beginPath();c.rect(0,top,pw,ph);c.clip();
        c.strokeStyle='#facc15';c.beginPath();
        c.moveTo(from,y(a.price));c.lineTo(to,yEnd);c.stroke();
        const label=measurementLabel(),width=c.measureText(label).width+14;
        const left=Math.max(0,Math.min(pw-width,to+10));
        const labelTop=Math.max(top,Math.min(top+ph-22,yEnd-27));
        c.fillStyle='#101827';c.fillRect(left,labelTop,width,22);
        c.fillStyle='#facc15';c.fillText(label,left+7,labelTop+11);
        c.restore();
      }
    }
    $('liveQuote').textContent=fmt(last.close)+' USD';
    if(selected!==null&&index.has(selected)){const b=bars[index.get(selected)];$('liveDetail').textContent=time(b.time)+' | O '+fmt(b.open)+' H '+fmt(b.high)+' L '+fmt(b.low)+' C '+fmt(b.close)+(b.is_open?' | OPEN':' | CLOSED')}
  }
  function pointer(e){
    const rect=canvas.getBoundingClientRect();
    return {x:e.clientX-rect.left,y:e.clientY-rect.top};
  }

  function chartPoint(point){
    if(!geometry)return null;
    const {bars,step,pw,top,ph,low,high,tf}=geometry;
    if(point.x<0||point.x>=pw||point.y<top||point.y>top+ph)return null;
    const index=Math.floor(point.x/step);
    const stamp=bars[index]?.time??bars.at(-1).time+(index-bars.length+1)*tf*60;
    return {index,stamp,offset:point.x/step-index,price:high-(point.y-top)/ph*(high-low)};
  }

  function clearMeasurement(){
    measure=null;
    if(measureOutput){
      measureOutput.hidden=true;
      measureOutput.textContent='';
    }
  }

  function measurementLabel(){
    const delta=measure.end.price-measure.start.price;
    const configuredPip=Number(document.querySelector('#strategyEditor [name=pip_size], #form [name=pip_size]')?.value);
    const pip=Number.isFinite(configuredPip)&&configuredPip>0?configuredPip:(euro?.0001:.01);
    const count=Math.abs(measure.end.index-measure.start.index);
    return `${count} bars | Δ ${delta.toFixed(detailPrecision)} USD | ${(delta/pip).toFixed(1)} pips`;
  }

  function updateMeasurement(point){
    if(!point)return;
    measure.end=point;
    if(!measureOutput)return;
    measureOutput.textContent=measurementLabel();
    measureOutput.hidden=false;
  }

  function priceAxis(point){
    return geometry&&point.x>=geometry.pw&&point.x<canvas.clientWidth
      &&point.y>=geometry.top&&point.y<=geometry.top+geometry.ph;
  }

  function useAutoScale(){
    priceRange=null;
    autoScale?.setAttribute('aria-pressed','true');
    draw();
  }

  function scalePrice(factor, fraction, low, high){
    const range=Math.max(euro?.00001:.001,Math.min(1e7,(high-low)*factor));
    const anchor=high-fraction*(high-low);
    const nextHigh=anchor+fraction*range;
    priceRange={low:nextHigh-range,high:nextHigh};
    autoScale?.setAttribute('aria-pressed','false');
    draw();
  }

  autoScale?.addEventListener('click',useAutoScale);
  canvas.addEventListener('dblclick',e=>{
    if(priceAxis(pointer(e)))useAutoScale();
  });
  shiftToggle?.addEventListener('change',draw);
  crossToggle?.addEventListener('change',()=>{
    clearMeasurement();
    canvas.classList.toggle('measuring',crossToggle.checked);
    draw();
  });
  canvas.addEventListener('click',e=>{if(suppressClick){suppressClick=false;return}if(!geometry)return;if(crossToggle?.checked&&!drawing)return;if(drawing){let py=e.clientY-canvas.getBoundingClientRect().top;if(py>=geometry.top&&py<=geometry.top+geometry.ph){levels.push(geometry.high-(py-geometry.top)/geometry.ph*(geometry.high-geometry.low));drawing=false;$('drawLevel').textContent='خط افقی';draw()}return}const i=Math.floor((e.clientX-canvas.getBoundingClientRect().left)/geometry.step);if(i>=0&&i<geometry.bars.length){selected=geometry.bars[i].time;onSelect(selected);draw()}});
  $('liveLimit').onchange=()=>{viewCount=Number($('liveLimit').value);back=0;draw()};
  $('chartTF').onchange=()=>{back=0;selected=null;clearMeasurement();draw()};
  $('drawLevel').onclick=()=>{drawing=!drawing;$('drawLevel').textContent=drawing?'قیمت را روی نمودار انتخاب کنید':'خط افقی'};$('clearLevels').onclick=()=>{levels=[];drawing=false;$('drawLevel').textContent='خط افقی';draw()};
  $('chartType').onchange=draw;$('showSMA').onchange=draw;
  function zoom(f, anchor){
    const count=Math.max(10,Math.min(maxBars,Math.round(viewCount*f)));
    if(anchor!==undefined&&geometry&&!(shiftToggle?.checked&&back===0)){
      const visible=Math.min(count,geometry.all);
      const left=geometry.start+anchor*geometry.bars.length-anchor*visible;
      back=geometry.all-visible-Math.round(left);
    }
    viewCount=count;
    draw();
  }
  $('zoomIn').onclick=()=>zoom(.75);$('zoomOut').onclick=()=>zoom(1.33);
  function pan(n){back=Math.max(0,Math.min((geometry?.maxBack??0),back+n));draw()}
  $('panLeft').onclick=()=>pan(Math.max(1,Math.floor(viewCount/4)));$('panRight').onclick=()=>pan(-Math.max(1,Math.floor(viewCount/4)));
  for(const id of ['showPriceLine','priceLineColor','priceLineDash','priceLineWidth',
    ...['ENTRY','SL','TP'].flatMap(label=>['color'+label,'dash'+label,'width'+label])]){
    document.getElementById(id)?.addEventListener('input',draw);
  }
  $('chartLive').onclick=()=>{back=0;viewCount=Number($('liveLimit').value);selected=null;draw();onLive()};
  $('chartExpand').onclick=()=>{const slot=canvas.closest('.slot');slot.classList.toggle('expanded');$('chartExpand').textContent=slot.classList.contains('expanded')?'خروج از تمام صفحه':'تمام صفحه';draw()};
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape')return;
    if(measure){clearMeasurement();draw();return;}
    if(canvas.closest('.slot').classList.contains('expanded'))$('chartExpand').click();
  });
  shifter.addEventListener('input',()=>{
    back=Number(shifter.max)-Number(shifter.value);
    draw();
  });
  canvas.addEventListener('wheel',e=>{
    if(!geometry)return;
    const point=pointer(e);
    const x=point.x;
    if(priceAxis(point)&&e.deltaY){
      e.preventDefault();
      scalePrice(e.deltaY>0?1.15:1/1.15,(point.y-geometry.top)/geometry.ph,geometry.low,geometry.high);
      return;
    }
    if(x<0||x>=geometry.pw)return;
    const horizontal=Math.abs(e.deltaX)>Math.abs(e.deltaY);
    const delta=horizontal?e.deltaX:e.deltaY;
    if(!delta)return;
    e.preventDefault();
    if(e.shiftKey||horizontal){
      pan(Math.sign(delta)*Math.max(1,Math.round(viewCount/12)));
    }else{
      zoom(delta>0?1.15:.87,Math.min(1,x/geometry.candleWidth));
    }
  },{passive:false});
  canvas.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;
    suppressClick=false;
    const coordinates=pointer(e);
    if(priceAxis(coordinates)){
      const {top,ph,low,high}=geometry;
      scaleDrag={y:e.clientY,fraction:(coordinates.y-top)/ph,low,high};
      cross=null;
      canvas.setPointerCapture(e.pointerId);
      return;
    }
    if(drawing)return;
    if(crossToggle?.checked&&!e.shiftKey){
      const point=chartPoint(coordinates);
      if(!point)return;
      measure={start:point,end:point,active:true};
      cross=pointer(e);
      canvas.setPointerCapture(e.pointerId);
      updateMeasurement(point);
      draw();
    }else if(geometry&&e.pointerType==='mouse'&&chartPoint(coordinates)){
      const {low,high,ph}=geometry;
      drag={x:e.clientX,y:e.clientY,back,low,high,ph,axis:e.shiftKey?'vertical':null};
      canvas.setPointerCapture(e.pointerId);
    }
  });
  canvas.addEventListener('pointerup',e=>{
    scaleDrag=null;
    if(measure?.active){
      updateMeasurement(chartPoint(pointer(e)));
      measure.active=false;
      draw();
    }
    drag=null;
  });
  canvas.addEventListener('pointercancel',()=>{
    scaleDrag=null;
    if(measure?.active){clearMeasurement();draw();}
    drag=null;
  });
  canvas.addEventListener('pointermove',e=>{
    cross=pointer(e);
    canvas.classList.toggle('price-axis',Boolean(scaleDrag||priceAxis(cross)));
    if(scaleDrag){
      const delta=e.clientY-scaleDrag.y;
      scalePrice(Math.exp(Math.max(-10,Math.min(10,delta/150))),scaleDrag.fraction,scaleDrag.low,scaleDrag.high);
      return;
    }
    if(measure?.active)updateMeasurement(chartPoint(cross));
    if(drag&&geometry){
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(Math.max(Math.abs(dx),Math.abs(dy))>=4){
        suppressClick=true;
        drag.axis??=Math.abs(dy)>Math.abs(dx)?'vertical':'horizontal';
        if(drag.axis==='vertical'){
          const delta=dy/drag.ph*(drag.high-drag.low);
          priceRange={low:drag.low+delta,high:drag.high+delta};
          autoScale?.setAttribute('aria-pressed','false');
        }else{
          back=Math.max(0,Math.min(geometry.maxBack,drag.back+Math.round(dx/geometry.step)));
        }
      }
    }
    draw();
  });
  canvas.addEventListener('pointerleave',()=>{cross=null;if(!scaleDrag)canvas.classList.toggle('price-axis',false);draw()});
  for(const id of ['showGaps','showAllGaps','showTrades'])$(id).onchange=draw;
  window.addEventListener('resize',draw);
  return {setData(data,{reset=false}={}){
    snapshot=data;
    if(reset){back=0;selected=null;cross=null;levels=[];clearMeasurement();priceRange=null;scaleDrag=null;autoScale?.setAttribute('aria-pressed','true');viewCount=Number($('liveLimit').value)}
    if(!snapshot?.candles.length){const c=canvas.getContext('2d');c.clearRect(0,0,canvas.width,canvas.height);geometry=null;shifter.disabled=true;shifter.max='0';shifter.value='0';$('liveQuote').textContent='—';$('liveDetail').textContent='داده‌ای برای نمایش وجود ندارد';showVisibleRange([]);return}
    draw();
  },draw,focus(stamp){
    if(!snapshot?.candles.length)return;
    const tf=Number($('chartTF').value),all=aggregate(snapshot.candles,tf),t=Math.floor(stamp/(tf*60))*tf*60;
    let i=all.findIndex(b=>b.time===t);
    if(i<0&&stamp===t)i=all.findIndex(b=>b.time===t-tf*60);
    if(i<0)return;
    back=Math.max(0,all.length-1-i-Math.floor(viewCount/2));selected=all[i].time;draw();
  }};
};

