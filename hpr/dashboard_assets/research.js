let strategySettingsRevision=0;
const researchCatalog=JSON.parse(document.getElementById('researchCatalog')?.textContent||'{}');
const strategyControls = {immediate: "Immediate", pullback: "Pullback", immediate_25pip: "Immediate25", range_breakout: "RangeBreakout", breakout_retest: "BreakoutRetest", failed_breakout: "FailedBreakout", inside_bar_breakout: "InsideBarBreakout", swing_sweep_reversal: "SwingSweepReversal", opening_range_breakout: "OpeningRangeBreakout", compression_breakout: "CompressionBreakout", double_top_bottom: "DoubleTopBottom", donchian_atr_breakout: "DonchianATRBreakout", outside_bar_reversal: "OutsideBarReversal", structure_retest: "StructureRetest", second_pullback_breakout: "SecondPullbackBreakout", three_bar_reversal: "ThreeBarReversal", vwap_reclaim: "VWAPReclaim", prior_day_breakout: "PriorDayBreakout", prior_day_rejection: "PriorDayRejection", ema_channel_breakout: "EMAChannelBreakout", bollinger_reentry: "BollingerReentry", trendline_breakout: "TrendlineBreakout", flag_breakout: "FlagBreakout", failed_outside_breakout: "FailedOutsideBreakout", rsi_bullish_divergence: "RsiBullishDivergence", nr7_breakout: "Nr7Breakout", rising_three_methods: "RisingThreeMethods", gap_fade: "GapFade", opening_drive_pullback: "OpeningDrivePullback", previous_day_midpoint_rejection: "PreviousDayMidpointRejection", bollinger_keltner_squeeze: "BollingerKeltnerSqueeze", measured_move_continuation: "MeasuredMoveContinuation", macd_zero_line_pullback: "MacdZeroLinePullback", climactic_range_reversal: "ClimacticRangeReversal", gap_and_go: "GapAndGo", opening_range_retest: "OpeningRangeRetest", vwap_first_pullback: "VwapFirstPullback", initial_balance_extension_fade: "InitialBalanceExtensionFade", asia_range_sweep: "AsiaRangeSweep", rsi_failure_swing: "RsiFailureSwing", stochastic_trend_pullback: "StochasticTrendPullback", adx_dmi_trend_ignition: "AdxDmiTrendIgnition", supertrend_flip: "SupertrendFlip", psar_flip: "PsarFlip", ema_9_21_crossover: "Ema921Crossover", cci_recross: "CciRecross", macd_histogram_hook: "MacdHistogramHook", heikin_ashi_turn: "HeikinAshiTurn", three_push_exhaustion: "ThreePushExhaustion", symmetrical_triangle_breakout: "SymmetricalTriangleBreakout", tweezer_reversal: "TweezerReversal", marubozu_midpoint_hold: "MarubozuMidpointHold", failed_opening_drive: "FailedOpeningDrive", moving_average_pullback: "MovingAveragePullback"};
const strategyLabel=mode=>researchCatalog[mode]?.title??({immediate:'Immediate',pullback:'Pullback',immediate_25pip:'Immediate · Pip SL',range_breakout:'Range Breakout',breakout_retest:'Breakout Retest',failed_breakout:'Failed Breakout',inside_bar_breakout:'Inside Bar Breakout',swing_sweep_reversal:'Swing Sweep Reversal',opening_range_breakout:'Opening Range Breakout',compression_breakout:'Compression Breakout',double_top_bottom:'Double Top / Double Bottom',donchian_atr_breakout:'Donchian Breakout + ATR',outside_bar_reversal:'Outside Bar Reversal',structure_retest:'Break of Structure Retest',second_pullback_breakout:'Second Pullback Breakout',three_bar_reversal:'Three-Bar Reversal',vwap_reclaim:'VWAP بر پایهٔ Tick Volume',prior_day_breakout:'Previous Day Range Breakout',prior_day_rejection:'Previous Day High/Low Rejection',ema_channel_breakout:'EMA Channel Breakout',bollinger_reentry:'Bollinger Band Re-entry',trendline_breakout:'Trendline Breakout',flag_breakout:'Flag Breakout',failed_outside_breakout:'Failed Outside-Bar Breakout',rsi_bullish_divergence:'RSI Bullish Divergence',nr7_breakout:'NR7 Breakout',rising_three_methods:'Rising Three Methods',gap_fade:'Gap Fade',opening_drive_pullback:'Opening Drive Pullback',previous_day_midpoint_rejection:'Previous Day Midpoint Rejection',bollinger_keltner_squeeze:'Bollinger Keltner Squeeze',measured_move_continuation:'Measured Move Continuation',macd_zero_line_pullback:'MACD Zero Line Pullback',climactic_range_reversal:'Climactic Range Reversal',gap_and_go:'Gap and Go',opening_range_retest:'Opening Range Retest',vwap_first_pullback:'VWAP First Pullback',initial_balance_extension_fade:'Initial Balance Extension Fade',asia_range_sweep:'Asia Range Sweep',rsi_failure_swing:'RSI Failure Swing',stochastic_trend_pullback:'Stochastic Trend Pullback',adx_dmi_trend_ignition:'ADX DMI Trend Ignition',supertrend_flip:'Supertrend Flip',psar_flip:'PSAR Flip',ema_9_21_crossover:'EMA 9 21 Crossover',cci_recross:'CCI Recross',macd_histogram_hook:'MACD Histogram Hook',heikin_ashi_turn:'Heikin Ashi Turn',three_push_exhaustion:'Three Push Exhaustion',symmetrical_triangle_breakout:'Symmetrical Triangle Breakout',tweezer_reversal:'Tweezer Reversal',marubozu_midpoint_hold:'Marubozu Midpoint Hold',failed_opening_drive:'Failed Opening Drive',moving_average_pullback:'پولبک به مویینگ اورج'})[mode]??mode;
const strategyColors = {immediate: "#60a5fa", pullback: "#fb923c", immediate_25pip: "#c084fc", range_breakout: "#f6c768", breakout_retest: "#2dd4bf", failed_breakout: "#f472b6", inside_bar_breakout: "#fbbf24", swing_sweep_reversal: "#a78bfa", opening_range_breakout: "#38bdf8", compression_breakout: "#34d399", double_top_bottom: "#f472b6", donchian_atr_breakout: "#38bdf8", outside_bar_reversal: "#a78bfa", structure_retest: "#34d399", second_pullback_breakout: "#fbbf24", three_bar_reversal: "#a78bfa", vwap_reclaim: "#38bdf8", prior_day_breakout: "#34d399", prior_day_rejection: "#f472b6", ema_channel_breakout: "#fb923c", bollinger_reentry: "#60a5fa", trendline_breakout: "#c084fc", flag_breakout: "#2dd4bf", failed_outside_breakout: "#f87171", rsi_bullish_divergence: "#60a5fa", nr7_breakout: "#60a5fa", rising_three_methods: "#60a5fa", gap_fade: "#60a5fa", opening_drive_pullback: "#60a5fa", previous_day_midpoint_rejection: "#60a5fa", bollinger_keltner_squeeze: "#60a5fa", measured_move_continuation: "#60a5fa", macd_zero_line_pullback: "#60a5fa", climactic_range_reversal: "#60a5fa", gap_and_go: "#60a5fa", opening_range_retest: "#60a5fa", vwap_first_pullback: "#60a5fa", initial_balance_extension_fade: "#60a5fa", asia_range_sweep: "#60a5fa", rsi_failure_swing: "#60a5fa", stochastic_trend_pullback: "#60a5fa", adx_dmi_trend_ignition: "#60a5fa", supertrend_flip: "#60a5fa", psar_flip: "#60a5fa", ema_9_21_crossover: "#60a5fa", cci_recross: "#60a5fa", macd_histogram_hook: "#60a5fa", heikin_ashi_turn: "#60a5fa", three_push_exhaustion: "#60a5fa", symmetrical_triangle_breakout: "#60a5fa", tweezer_reversal: "#60a5fa", marubozu_midpoint_hold: "#60a5fa", failed_opening_drive: "#60a5fa", moving_average_pullback: "#fbbf24"};
const $=id=>document.getElementById(id);
let activeStrategy='immediate',report=null,timer=null,busy=false,eventLimit=100,tradeLimit=100;
const reports=new Map(),runMessages=new Map();
function selectedStrategies(){
  if(activeStrategy!=='compare')return activeStrategy;
  return Object.keys(strategyControls).filter(mode=>$("exec"+strategyControls[mode]).checked).join(",");
}
function researchParams(strategies=selectedStrategies()){
  if(!strategies)throw Error('حداقل یک استراتژی برای اجرا انتخاب کنید.');
  return new URLSearchParams({strategies,use_saved:'true'});
}
const num=x=>x==null?'—':Number(x).toLocaleString('en-US',{maximumFractionDigits:document.body.dataset.symbol==='EURUSD'?6:3});
const dt=x=>new Date(x*1000).toISOString().slice(0,16).replace('T',' ');
const iso=x=>new Date(x*1000).toISOString().slice(0,16);
function updateSelectedRange(){
  for(const [field,id] of [['start','selectedRangeStart'],['end','selectedRangeEnd']]){
    const value=$(field).value,output=$(id);
    output.textContent=value?value.replace('T',' '):'—';
    if(value)output.dateTime=value+'Z';
    else output.removeAttribute('datetime');
  }
  const hasEnd=Boolean($('end').value);
  $('selectedRangeEnd').hidden=!hasEnd;
  $('openRangeEnd').hidden=hasEnd;
}
for(const id of ['start','end'])$(id).addEventListener('input',updateSelectedRange);
function table(id,headers,rows){const t=$(id);t.replaceChildren();let h=t.createTHead().insertRow();headers.forEach(v=>{let c=document.createElement('th');c.textContent=v;h.append(c)});let b=t.createTBody();rows.forEach(row=>{let r=b.insertRow();row.forEach(v=>r.insertCell().textContent=v)})}
async function status(){
  try{
    const response=await fetch('research/status');
    if(!response.ok)throw Error('دیتابیس در دسترس نیست');
    const data=await response.json();
    $('status').textContent=data.count+' کندل بسته‌شده';
    if(data.count){
      if(!$('start').value&&!$('start').dataset.preferenceSet)$('start').value=iso(document.body?.dataset?.historical ? data.first : Math.max(data.first,data.last-3600));
      if(!$('end').value&&!$('end').dataset.preferenceSet)$('end').value=iso(data.last);
    }
  }catch(error){$('status').textContent=error.message}
  updateSelectedRange();
}
function backtestSourceAvailable(){
  if($('replayMode').value!=='samples')return true;
  $('message').textContent='برای Backtest یا شبیه‌سازی، M1 یا منبع ترکیبی را انتخاب کنید.';
  return false;
}
async function execute(live,scope=activeStrategy,strategies=selectedStrategies()){
  if(busy||!$('form').reportValidity()||!backtestSourceAvailable())return;
  busy=true;$('run').disabled=true;
  try{
    const query=researchParams(strategies);
    query.set('start',Math.floor(Date.parse($('start').value+'Z')/1000));
    if($('end').value&&!live)query.set('end',Math.floor(Date.parse($('end').value+'Z')/1000));
    query.set('live',live);
    query.set('mode',$('replayMode').value);
    const response=await fetch('research/run?'+query);
    const result=await response.json();
    if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'پارامتر نامعتبر');
    reports.set(scope,result);
    runMessages.set(scope,'آخرین کندل: '+dt(result.candles.at(-1).time)+' UTC'+
      (result.results.some(r=>r.order_history?.some(o=>o.rejection))?' · بعضی سفارش‌ها به‌دلیل سطح نامعتبر رد شدند.':'')+
      (result.results.some(r=>r.data?.vwap?.usable_candles===0)?' · دادهٔ کافی از ابتدای جلسه برای VWAP موجود نیست.':''));
    if(activeStrategy===scope){
      $('backtestReport').open=true;
      renderBacktest();
      if(!live)showBacktestChart();
    }
  }catch(error){
    runMessages.set(scope,error.message);
    if(activeStrategy===scope)$('message').textContent=error.message;
  }finally{busy=false;$('run').disabled=timer!==null;}
}
function chart(id){let c=$(id),w=c.clientWidth||600,h=320,d=devicePixelRatio||1;c.width=w*d;c.height=h*d;let ctx=c.getContext('2d');ctx.scale(d,d);return {ctx,w,h}}
function equity(){let {ctx,w,h}=chart('equity'),series=report.results.map(r=>r.equity_curve),lo=Infinity,hi=-Infinity;series.forEach(s=>s.forEach(p=>{lo=Math.min(lo,p.equity);hi=Math.max(hi,p.equity)}));series.forEach((s,j)=>{ctx.strokeStyle=strategyColors[report.results[j].strategy];ctx.beginPath();s.forEach((p,i)=>{let x=10+i*(w-20)/Math.max(1,s.length-1),y=15+(hi-p.equity)/(hi-lo||1)*(h-30);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()});ctx.fillStyle='#a5b5cc';ctx.fillText(num(hi),10,12);ctx.fillText(num(lo),10,h-5)}
function renderBacktest(){
  report=reports.get(activeStrategy)??null;
  $('message').textContent=runMessages.get(activeStrategy)??'';
  $('backtestEmpty').hidden=Boolean(report);
  $('backtestResultBody').hidden=!report;
  $('download').disabled=!report;
  if(report)drawBacktest();
}
function drawBacktest(){
  const s=report.scan;
  $('stats').replaceChildren();
  for(const [label,value] of [['کندل',s.candles],['سیگنال معتبر',s.qualified_spikes],['وقفهٔ داده',s.discontinuities]]){
    const item=document.createElement('div'),count=document.createElement('b');
    item.className='stat';item.textContent=label;count.textContent=num(value);item.append(count);$('stats').append(item);
  }
  table('comparison',['روش','سیگنال معتبر','معاملات','سود خالص ($)','درصد برد','Profit Factor','Drawdown ($)','موقعیت باز'],
    report.results.map(r=>[strategyLabel(r.strategy),num(r.qualified_spikes),r.metrics.trades,num(r.metrics.net_profit),
      num(r.metrics.win_rate),num(r.metrics.profit_factor),num(r.metrics.max_drawdown),r.open_position?.side||'—']));
  const events=s.events.filter(event=>event.qualified).slice(0,eventLimit);
  table('events',['زمان UTC','نوع','جهت','کف','سقف','اندازه','استراتژی‌های دارای سیگنال','نمودار'],
    events.map(e=>[dt(e.confirmed_at),e.kind==="p_gap"||!e.kind?"P-Gap":strategyLabel(e.kind),e.direction,
      num(e.range_low??e.gap_low),num(e.range_high??e.gap_high),num(e.gap_size??(e.range_high==null?null:e.range_high-e.range_low)),
      e.qualified_strategies?.map(strategyLabel).join('، ')||'—','']));
  Array.from($('events').tBodies[0].rows).forEach((row,index)=>{
    const button=document.createElement('button');
    button.type='button';button.textContent='نمایش روی چارت';
    button.onclick=()=>showBacktestChart(null,events[index].third_time);
    row.cells[row.cells.length-1].append(button);
  });
  drawBacktestTrades();
  if($('equityPanel').open)equity();
  window.dispatchEvent(new Event('hpr-report'));
}
function showBacktestChart(trade=null,stamp=null){
  window.dispatchEvent(new Event('hpr-replay-exit'));
  $('showTrades').checked=true;
  const results=trade?[{strategy:trade.strategy,trades:[trade]}]:report.results;
  const events=trade?report.scan.events.map(event=>({...event,qualified:event.qualified_strategies?.includes(trade.strategy)??event.qualified})):report.scan.events;
  const snapshot={candles:report.candles,events,results,levels:trade?[trade]:[]};
  const focus=stamp??trade?.entry_time??results.flatMap(result=>result.trades).reduce((latest,item)=>Math.max(latest,item.entry_time),-Infinity);
  window.dispatchEvent(new CustomEvent('hpr-backtest-frame',{detail:{snapshot,focus}}));
  if(trade||stamp!==null)$('livePrice').scrollIntoView({block:'center'});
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
function downloadJSON(payload,filename){
  const url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
  const link=document.createElement('a');
  link.href=url;link.download=filename;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$('form').onsubmit=event=>{event.preventDefault();execute(false)};
$('live').onclick=()=>{
  if(timer!==null||busy||!$('form').reportValidity()||!backtestSourceAvailable())return;
  const scope=activeStrategy,strategies=selectedStrategies();
  if(!strategies){$('message').textContent='حداقل یک استراتژی برای اجرا انتخاب کنید.';return;}
  $('live').disabled=true;$('stop').disabled=false;
  timer=setInterval(()=>execute(true,scope,strategies),10000);
  execute(true,scope,strategies);
};
$('stop').onclick=()=>{
  clearInterval(timer);timer=null;$('run').disabled=busy;$('live').disabled=false;$('stop').disabled=true;
};
$('moreEvents').onclick=()=>{eventLimit+=100;if(report)drawBacktest()};
$('moreTrades').onclick=()=>{tradeLimit+=100;if(report)drawBacktest()};
$('download').onclick=()=>{if(report)downloadJSON(report,'hpr-backtest-'+activeStrategy+'.json')};
$('equityPanel').ontoggle=()=>{if(report&&$('equityPanel').open)equity()};
window.addEventListener('resize',()=>{if(report&&$('equityPanel').open)equity()});
status();

const strategyFieldLabels={
  reward:['هدف R',.000001], tp_price:['حد سود مستقیم · TP',.000001,true],
  sl_price:['حد ضرر مستقیم · SL',.000001,true], sl_buffer:['فاصلهٔ SL از C1 (دلار)',0],
  min_gap:['حداقل فاصلهٔ Gap (دلار)',0], body:['حداقل نسبت بدنه',0],
  location:['حداقل موقعیت Close',0], capital:['سرمایهٔ شبیه‌سازی (دلار)',.01],
  quantity:[document.body?.dataset?.symbol==='EURUSD'?'حجم (واحد EUR)':'حجم (اونس)',.001], spread:['Spread',0],
  slippage:['Slippage',0], commission:['Commission',0],
  wait:['حداکثر انتظار (کندل)',1], pip_size:['اندازهٔ یک پیپ (دلار)',.000001],
  inside_wait_bars:['مهلت شکست کندل مادر (کندل)',1],
  swing_max_age:['حداکثر عمر Swing (کندل)',3],
  session_start_minute:['شروع جلسه (UTC)',0],
  opening_minutes:['مدت محدودهٔ آغاز (دقیقه)',1],
  double_tolerance_ticks:['حداکثر اختلاف دو قله یا کف (Tick)',1],
  double_window_bars:['حداکثر فاصله یا انتظار الگو (کندل)',3],
  donchian_bars:['طول کانال Donchian (کندل)',2],
  atr_factor:['ضریب حداقل دامنه نسبت به ATR14',.000001],
  outside_close_location:['حداقل موقعیت Close از سمت مخالف',.500001],
  bollinger_deviation:['ضریب انحراف معیار Bollinger',.000001],
  failure_bars:['مهلت بازگشت به محدوده (کندل)',1],
  retest_bars:['مهلت بازآزمایی (کندل)',1], tick_size:['اندازهٔ یک Tick',.000001],
  stop_pips:['فاصلهٔ حد ضرر (پیپ)',.000001], range_bars:['تعداد کندل‌های محدوده',2],
};
const strategyFieldOrder={
  immediate:['sl_buffer','sl_price','reward','tp_price'],
  pullback:['wait','sl_buffer','sl_price','reward','tp_price'],
  immediate_25pip:['stop_pips','pip_size','reward','tp_price'],
  range_breakout:['range_bars','reward'],
  breakout_retest:['range_bars','retest_bars','tick_size','reward'],
  failed_breakout:['range_bars','failure_bars','tick_size','reward'],
  second_pullback_breakout:['tick_size','reward'],
  three_bar_reversal:['tick_size','reward'],
  vwap_reclaim:['session_start_minute','tick_size','reward'],
  prior_day_breakout:['tick_size','reward'],
  prior_day_rejection:['tick_size','reward'],
  ema_channel_breakout:['tick_size','reward'],
  bollinger_reentry:['bollinger_deviation','tick_size','reward'],
  trendline_breakout:['swing_max_age','tick_size','reward'],
  flag_breakout:['tick_size','reward'],
  failed_outside_breakout:['tick_size','reward'],
  rsi_bullish_divergence:['tick_size','reward'],
  nr7_breakout:['tick_size','reward'],
  rising_three_methods:['tick_size','reward'],
  gap_fade:['session_start_minute','tick_size','reward'],
  opening_drive_pullback:['session_start_minute','tick_size','reward'],
  previous_day_midpoint_rejection:['session_start_minute','tick_size','reward'],
  bollinger_keltner_squeeze:['tick_size','reward'],
  measured_move_continuation:['tick_size','reward'],
  macd_zero_line_pullback:['tick_size','reward'],
  climactic_range_reversal:['tick_size','reward'],
  gap_and_go:['session_start_minute','tick_size','reward'],
  opening_range_retest:['session_start_minute','tick_size','reward'],
  vwap_first_pullback:['session_start_minute','tick_size','reward'],
  initial_balance_extension_fade:['session_start_minute','tick_size','reward'],
  asia_range_sweep:['tick_size','reward'],
  rsi_failure_swing:['tick_size','reward'],
  stochastic_trend_pullback:['tick_size','reward'],
  adx_dmi_trend_ignition:['tick_size','reward'],
  supertrend_flip:['tick_size','reward'],
  psar_flip:['tick_size','reward'],
  ema_9_21_crossover:['tick_size','reward'],
  cci_recross:['tick_size','reward'],
  macd_histogram_hook:['tick_size','reward'],
  heikin_ashi_turn:['tick_size','reward'],
  three_push_exhaustion:['tick_size','reward'],
  symmetrical_triangle_breakout:['tick_size','reward'],
  tweezer_reversal:['tick_size','reward'],
  marubozu_midpoint_hold:['tick_size','reward'],
  failed_opening_drive:['session_start_minute','tick_size','reward'],
  moving_average_pullback:['tick_size','reward'],
  double_top_bottom:['double_tolerance_ticks','double_window_bars','tick_size','reward'],
  donchian_atr_breakout:['donchian_bars','atr_factor','tick_size','reward'],
  outside_bar_reversal:['outside_close_location','tick_size','reward'],
  structure_retest:['swing_max_age','retest_bars','tick_size','reward'],
  inside_bar_breakout:['inside_wait_bars','tick_size','reward'],
  swing_sweep_reversal:['swing_max_age','tick_size','reward'],
  opening_range_breakout:['session_start_minute','opening_minutes','tick_size','reward'],
  compression_breakout:['tick_size','reward'],
};
const editor=$('strategyEditor'),editorFields=$('strategyEditorFields');
const importer=$('importStrategy'),exporter=$('exportStrategy');
const drafts=new Map();
const saveStrategy=$('saveStrategy'),editorStatus=$('strategyEditorStatus');
const strategyEndpoint=mode=>'research/strategy-settings/'+encodeURIComponent(mode);
let editorLoad=0;
const strategyProfiles=new Map();

for(const key of Object.keys(researchCatalog)){
  strategyControls[key]=key;
  strategyColors[key]='#60a5fa';
  strategyFieldOrder[key]=['tick_size','reward'];
}
function showStrategyFields(mode, values){
  const usesRange=strategyFieldOrder[mode].includes('range_bars');
  const sections=[
    ...(!strategyFieldOrder[mode].includes('sl_buffer')&&mode!=='immediate_25pip'?[]:[['تشخیص P-Gap',['min_gap','body','location']]]),
    [usesRange?'محدوده و هدف':'ورود، حد ضرر و حد سود',strategyFieldOrder[mode]],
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
      if(name==='session_start_minute'){
        const minute=values[name]??0;
        input.type='time';
        input.required=true;
        input.value=[Math.floor(minute/60),minute%60].map(part=>String(part).padStart(2,'0')).join(':');
        label.append(input);
        grid.append(label);
        continue;
      }
      input.type='number';
      input.min=min;
      input.step=['wait','range_bars','retest_bars','failure_bars','inside_wait_bars','opening_minutes','swing_max_age','double_tolerance_ticks','double_window_bars','donchian_bars'].includes(name)?'1':'any';
      if(['range_bars','retest_bars','failure_bars','inside_wait_bars','opening_minutes'].includes(name))input.max='120';
      if(name==='swing_max_age'||name==='double_window_bars')input.max='720';
      if(name==='double_tolerance_ticks')input.max='10000';
      if(name==='bollinger_deviation')input.max='10';
      if(name==='donchian_bars')input.max='120';
      if(name==='outside_close_location')input.max='1';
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

function editedValues(){
  return Object.fromEntries([...new FormData(editor)].map(([key,value])=>{
    if(key==='session_start_minute'&&value){
      const [hours,minutes]=value.split(':').map(Number);
      return [key,hours*60+minutes];
    }
    return [key,value===''?null:Number(value)];
  }));
}
async function loadStrategyEditor(mode){
  const load=++editorLoad;
  saveStrategy.disabled=importer.disabled=true;
  editorFields.replaceChildren();
  if(mode==='compare')return;
  exporter.href=strategyEndpoint(mode)+'/export';
  if(drafts.has(mode)){
    showStrategyFields(mode,drafts.get(mode));
    saveStrategy.disabled=importer.disabled=false;
    editorStatus.textContent='تغییرات ذخیره نشده‌اند.';
    return;
  }
  editorStatus.textContent='در حال خواندن تنظیمات…';
  try{
    const response=await fetch(strategyEndpoint(mode),{cache:'no-store'});
    if(!response.ok)throw Error('خواندن تنظیمات ناموفق بود');
    const values=await response.json();
    if(load!==editorLoad)return;
    strategyProfiles.set(mode,response.headers.get('X-HPR-Profile'));
    showStrategyFields(mode,values);
    saveStrategy.disabled=importer.disabled=false;
    editorStatus.textContent='';
  }catch(error){if(load===editorLoad)editorStatus.textContent=error.message}
}

editorFields.addEventListener('input',()=>{
  drafts.set(activeStrategy,editedValues());
  editorStatus.textContent='تغییرات ذخیره نشده‌اند.';
});
editor.addEventListener('submit',async event=>{
  event.preventDefault();
  if(saveStrategy.disabled||activeStrategy==='compare')return;
  const mode=activeStrategy, load=editorLoad, values=editedValues();
  saveStrategy.disabled=true;
  try{
    const response=await fetch(strategyEndpoint(mode),{
      method:'PUT',headers:{'Content-Type':'application/json',
        ...(strategyProfiles.get(mode)?{'X-HPR-Profile':strategyProfiles.get(mode)}:{})},body:JSON.stringify(values),
    });
    if(!response.ok)throw Error('ذخیره ناموفق بود. مقادیر فرم یا وضعیت سرور را بررسی کنید.');
    if(JSON.stringify(drafts.get(mode))===JSON.stringify(values))drafts.delete(mode);
    strategySettingsRevision++;
    window.dispatchEvent(new Event('hpr-strategy-settings-saved'));
    if(load===editorLoad)editorStatus.textContent=drafts.has(mode)?'تغییرات جدید ذخیره نشده‌اند.':'ذخیره شد. اجرای بعدی از این تنظیمات استفاده می‌کند.';
  }catch(error){if(load===editorLoad)editorStatus.textContent=error.message}
  finally{if(load===editorLoad)saveStrategy.disabled=false;}
});
importer.addEventListener('change',async()=>{
  const file=importer.files[0],mode=activeStrategy,load=editorLoad;
  importer.value='';
  if(!file)return;
  importer.disabled=saveStrategy.disabled=true;
  try{
    if(file.size>32768)throw Error('فایل تنظیمات باید کوچک‌تر از ۳۲ کیلوبایت باشد.');
    let document;
    try{document=JSON.parse(await file.text())}catch{throw Error('فایل JSON معتبر نیست.')}
    if(!document||document.strategy!==mode)throw Error('فایل تنظیمات به این استراتژی تعلق ندارد.');
    const response=await fetch(strategyEndpoint(mode)+'/import',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(document),
    });
    if(!response.ok)throw Error('فایل با قالب یا فیلدهای این استراتژی سازگار نیست.');
    const values=await response.json();
    if(load!==editorLoad)return;
    showStrategyFields(mode,values);
    drafts.set(mode,editedValues());
    editorStatus.textContent='فایل آماده است. برای اعمال، «ذخیرهٔ تنظیمات» را بزنید.';
  }catch(error){if(load===editorLoad)editorStatus.textContent=error.message}
  finally{if(load===editorLoad)importer.disabled=saveStrategy.disabled=false;}
});

const tabs=[...document.querySelectorAll('#strategyTabs [role=tab]')];
const guides=document.querySelectorAll('[data-strategy-guide]');
function selectStrategyTab(tab){
  activeStrategy=tab.dataset.strategy;
  const picker=$('researchCatalogPicker');
  if(picker)picker.value=researchCatalog[activeStrategy]?activeStrategy:'';
  for(const item of tabs)if(item.hasAttribute('data-research-tab'))item.hidden=item!==tab;
  const preference=$('preferredStrategy');
  if(preference.value!==activeStrategy){
    preference.value=activeStrategy;
    preference.dispatchEvent(new Event('input',{bubbles:true}));
  }
  for(const item of tabs){
    item.tabIndex=item===tab?0:-1;
    item.setAttribute('aria-selected',String(item===tab));
    $(item.getAttribute('aria-controls')).hidden=item!==tab;
  }
  const workspace=$('strategyWorkspace');
  $(tab.getAttribute('aria-controls')).append(workspace);
  workspace.hidden=false;
  $('strategySettingsPanel').hidden=activeStrategy==='compare';
  for(const guide of guides)guide.hidden=guide.dataset.strategyGuide!==activeStrategy;
  $('compareChoices').hidden=activeStrategy!=='compare';
  loadStrategyEditor(activeStrategy);
  eventLimit=tradeLimit=100;
  renderBacktest();
  window.dispatchEvent(new Event('hpr-strategy-tab-changed'));
}
for(const tab of tabs){
  tab.addEventListener('click',()=>selectStrategyTab(tab));
  tab.addEventListener('keydown',event=>{
    const visible=tabs.filter(item=>!item.hidden);
    const index=visible.indexOf(tab);
    const next={ArrowLeft:(index+1)%visible.length,ArrowRight:(index-1+visible.length)%visible.length,
                Home:0,End:visible.length-1}[event.key];
    if(next===undefined)return;
    event.preventDefault();
    visible[next].focus();
    selectStrategyTab(visible[next]);
  });
}
$('researchCatalogPicker')?.addEventListener('change',event=>{
  const selected=tabs.find(tab=>tab.dataset.strategy===event.target.value);
  if(selected)selectStrategyTab(selected);
});
$('preferredStrategy').addEventListener('change',()=>{
  const tab=tabs.find(item=>item.dataset.strategy===$('preferredStrategy').value);
  if(tab&&tab.dataset.strategy!==activeStrategy)selectStrategyTab(tab);
});
selectStrategyTab(tabs[0]);
