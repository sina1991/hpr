"use strict";

const form = document.querySelector("form");
const summary = document.querySelector("#summary");
const windows = document.querySelector("#window");
const canvas = document.querySelector("canvas");
const table = document.querySelector("tbody");
const button = form.querySelector("button");
const formatUsd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const windowSize = 60;
let run;

function draw() {
  const offset = Number(windows.value);
  const candles = run?.candles.slice(offset, offset + windowSize) ?? [];
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  if (!candles.length) return;

  const start = candles[0].time;
  const end = candles.at(-1).time + 60;
  const marks = [];
  for (const trade of [...run.trades, ...(run.position ? [run.position] : [])]) {
    const candle = candles.find(bar => bar.time === trade.signal);
    if (candle) marks.push([trade.signal + 30, candle.close, "◆", "#4875df"]);
    marks.push([trade.entry_time, trade.entry, "▲", "#4875df"]);
    if (trade.reason) marks.push([trade.exit_time, trade.exit,
      trade.reason === "TP" ? "●" : "×", trade.reason === "TP" ? "#13946a" : "#df4545"]);
  }
  const visible = marks.filter(([time]) => start <= time && time < end);
  const low = Math.min(...candles.map(bar => bar.low), ...visible.map(mark => mark[1]));
  const high = Math.max(...candles.map(bar => bar.high), ...visible.map(mark => mark[1]));
  const x = time => 62 + (time - start) / (end - start) * (width - 72);
  const y = price => height - 23 - (price - low) / Math.max(high - low, .00001) * (height - 46);
  ctx.font = "12px system-ui";
  ctx.fillStyle = getComputedStyle(document.body).color;
  for (let i = 0; i <= 4; i++) {
    const price = low + (high - low) * i / 4;
    ctx.fillText(price.toFixed(5), 4, y(price));
  }
  for (const bar of candles) {
    const center = x(bar.time + 30);
    ctx.strokeStyle = ctx.fillStyle = bar.close >= bar.open ? "#13946a" : "#df4545";
    ctx.beginPath();
    ctx.moveTo(center, y(bar.high));
    ctx.lineTo(center, y(bar.low));
    ctx.stroke();
    ctx.fillRect(center - 2, Math.min(y(bar.open), y(bar.close)), 4,
      Math.max(1, Math.abs(y(bar.open) - y(bar.close))));
  }
  ctx.textAlign = "center";
  for (const [time, price, glyph, color] of visible) {
    ctx.fillStyle = color;
    ctx.fillText(glyph, x(time), y(price) + 4);
  }
}

function timeLabel(seconds) {
  return new Date(seconds * 1000).toISOString().slice(0, 19).replace("T", " ");
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  button.disabled = true;
  summary.textContent = "بازپخش در حال اجراست…";
  const query = new URLSearchParams();
  for (const key of ["start", "end"]) {
    const value = form.querySelector("#" + key).value;
    if (value) query.set(key, Date.parse(value + "Z") / 1000);
  }
  try {
    const response = await fetch("paper-chain/result?" + query, {cache: "no-store"});
    if (!response.ok) throw new Error(String(response.status));
    run = await response.json();
    const status = {
      complete: "پایان بازه",
      coverage_gap: "توقف بازپخش در اولین شکاف داده",
      no_coverage: "نمونهٔ قیمت با پوشش کافی در بازه پیدا نشد"
    }[run.status];
    summary.textContent = `${status} · موجودی تحقق‌یافته ${formatUsd.format(run.balance)} · دوره ${run.cycle} · مرحله ${run.stage} · پله ${run.step}`
      + (run.position ? " · پوزیشن باز در پایان" : run.awaiting_entry ? " · سیگنال در انتظار قیمت ورود" : "");
    table.replaceChildren();
    for (const trade of run.trades) {
      const row = table.insertRow();
      for (const value of [trade.cycle, trade.stage, trade.step, trade.side, timeLabel(trade.entry_time),
        trade.entry.toFixed(5), trade.reason, trade.exit.toFixed(5), trade.lots, formatUsd.format(trade.pnl)]) {
        row.insertCell().textContent = value;
      }
    }
    windows.replaceChildren();
    for (let i = 0; i < run.candles.length; i += windowSize) {
      const last = run.candles[Math.min(i + windowSize, run.candles.length) - 1];
      windows.add(new Option(timeLabel(run.candles[i].time) + " → " + timeLabel(last.time), i));
    }
    windows.disabled = !windows.options.length;
    draw();
  } catch (error) {
    run = null;
    table.replaceChildren();
    windows.replaceChildren();
    windows.disabled = true;
    draw();
    summary.textContent = "بازپخش در دسترس نیست. بازهٔ UTC را بررسی کنید. (" + error.message + ")";
  } finally {
    button.disabled = false;
  }
});

windows.addEventListener("change", draw);
new ResizeObserver(draw).observe(canvas);
form.requestSubmit();
