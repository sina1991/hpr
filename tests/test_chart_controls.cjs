const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const controls = new Map(), canvasEvents = new Map(), documentEvents = new Map();
const labels = [];
let lastCandleX = 0, selected = null, live = false;
const context = new Proxy({
  fillText(label) { labels.push(label); },
  measureText(label) { return {width: label.length * 6}; },
  fillRect(x, y, width) { if (width > 1 && width < 30) lastCandleX = x + width / 2; },
  clearRect() { lastCandleX = 0; },
}, {get: (target, key) => target[key] ?? (() => {})});

function control(id) {
  if (!controls.has(id)) controls.set(id, {
    value: {liveLimit: '60', chartTF: '1', chartType: 'candles'}[id] ?? '',
    checked: false,
    clientWidth: 876,
    clientHeight: 346,
    getContext: () => context,
    getBoundingClientRect: () => ({left: 0, top: 0}),
    setPointerCapture() {},
    setAttribute(name, value) { this[name] = value; },
    classList: {toggle() {}},
    addEventListener(event, callback) {
      this[event] = callback;
      if (id === 'livePrice') canvasEvents.set(event, callback);
    },
  });
  return controls.get(id);
}

const window = {addEventListener() {}};
const market = {symbol: 'XAUUSD'};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../hpr/dashboard_assets/chart-core.js'), 'utf8'), {
  window,
  document: {
    body: {dataset: market},
    getElementById: control,
    querySelector: () => ({value: '.1'}),
    addEventListener: (event, callback) => documentEvents.set(event, callback),
  },
});
const chart = window.HPRChart({onSelect: stamp => selected = stamp, onLive: () => live = true});
const bars = Array.from({length: 120}, (_, i) => ({time: i * 60, open: 100, high: 101, low: 99, close: 100.5}));
const data = {candles: bars, events: []};
const slider = control('chartShifter');
chart.setData(data, {reset: true});
assert.equal(slider.max, '60');
assert(lastCandleX > 790);
canvasEvents.get('click')({clientX: 790, clientY: 100});
assert.equal(selected, bars.at(-1).time);

const shift = control('chartShift');
shift.checked = true;
shift.change();
assert(lastCandleX > 390 && lastCandleX < 400);
chart.setData({...data, candles: [...bars, {...bars.at(-1), time: 7200}]});
assert(lastCandleX > 390 && lastCandleX < 400);

const wheel = canvasEvents.get('wheel');
let consumed = false;
wheel({clientX: 180, deltaX: 0, deltaY: -120, shiftKey: false, preventDefault: () => consumed = true});
assert(consumed);
assert(Number(slider.max) > 61);
assert(lastCandleX > 390 && lastCandleX < 400);
wheel({clientX: 180, deltaX: 0, deltaY: 120, shiftKey: true, preventDefault() {}});
assert(Number(slider.value) < Number(slider.max));
slider.value = '0';
slider.input();
assert.equal(slider.value, '0');
control('chartLive').onclick();
assert(live);
assert.equal(slider.value, slider.max);

const crosshair = control('chartCrosshair');
crosshair.checked = true;
crosshair.change();
const move = (event, x, y) => canvasEvents.get(event)({button: 0, clientX: x, clientY: y, pointerId: 1});
move('pointerdown', 380, 100);
move('pointermove', 420, 150);
move('pointerup', 420, 150);
const readout = control('chartMeasure');
assert.equal(readout.hidden, false);
assert.equal(readout.textContent, '6 bars | Δ -0.400 USD | -4.0 pips');
assert(labels.includes(readout.textContent));
assert(labels.some(label => label.endsWith(' UTC')));

move('pointerdown', 460, 110);
move('pointerup', 480, 120);
assert.match(readout.textContent, /^3 bars /);
documentEvents.get('keydown')({key: 'Escape'});
assert.equal(readout.hidden, true);

const autoScale = control('chartAutoScale');
assert.equal(autoScale['aria-pressed'], 'true');
labels.length = 0;
chart.draw();
const autoLabels = labels.slice(0, 7);
labels.length = 0;
wheel({clientX: 830, clientY: 165, deltaX: 0, deltaY: 120, preventDefault() {}});
assert.equal(autoScale['aria-pressed'], 'false');
assert.notDeepEqual(labels.slice(0, 7), autoLabels);
labels.length = 0;
canvasEvents.get('dblclick')({clientX: 830, clientY: 165});
assert.equal(autoScale['aria-pressed'], 'true');
assert.deepEqual(labels.slice(0, 7), autoLabels);
move('pointerdown', 830, 165);
move('pointermove', 830, 245);
move('pointerup', 830, 245);
assert.equal(autoScale['aria-pressed'], 'false');
autoScale.click();
assert.equal(autoScale['aria-pressed'], 'true');

const panPointer = (type, x, y, shiftKey=false) =>
  canvasEvents.get(type)({pointerType:'mouse',button:0,clientX:x,clientY:y,pointerId:1,shiftKey});
labels.length=0;
chart.draw();
const ticks = labels.slice(0,7).map(Number);
labels.length=0;
panPointer('pointerdown',180,145,true);
panPointer('pointermove',180,195,true);
panPointer('pointerup',180,195,true);
const shiftedTicks = labels.slice(0,7).map(Number);
assert(shiftedTicks[0]>ticks[0]);
assert(Math.abs((shiftedTicks[6]-shiftedTicks[0])-(ticks[6]-ticks[0]))<.02);
assert.equal(autoScale['aria-pressed'],'false');
autoScale.click();
crosshair.checked=false;
crosshair.change();
const latest=Number(slider.value);
panPointer('pointerdown',180,145);
panPointer('pointermove',240,150);
panPointer('pointerup',240,150);
assert(Number(slider.value)<latest);

for (const kind of ['line', 'ohlc', 'candles']) {
  control('chartType').value = kind;
  control('chartType').onchange();
}
control('chartTF').value = '5';
control('chartTF').onchange();
assert(slider.disabled);
control('chartTF').value = '1';
const midnight = Date.UTC(2026, 11, 10) / 1000;
const overnight = bars.map(({time, ...bar}) => ({...bar, time: midnight + time - 90 * 60}));
labels.length = 0;
chart.setData({candles: overnight, events: []}, {reset: true});
assert.equal(control('chartRangeStart').textContent, '2026-12-09 23:30');
assert.equal(control('chartRangeEnd').textContent, '2026-12-10 00:29');
assert(labels.includes('2026-12-09'));
assert(labels.includes('2026-12-10'));
slider.value = '0';
slider.input();
assert.equal(control('chartRangeStart').textContent, '2026-12-09 22:30');
assert.equal(control('chartRangeEnd').textContent, '2026-12-09 23:29');
chart.setData({candles: [], events: []}, {reset: true});
assert(slider.disabled);
assert(control('chartRange').hidden);
assert.equal(control('liveQuote').textContent, '—');
market.symbol = 'EURUSD';
const eurChart = window.HPRChart();
eurChart.setData({candles: [{time: midnight, open: 1.08321, high: 1.08324, low: 1.08320, close: 1.08323}], events: []}, {reset: true});
assert.equal(control('liveQuote').textContent, '1.083230 USD');
console.log('Chart startup, navigation, live shift, crosshair, and empty data passed.');
