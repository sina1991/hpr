"use strict";

const reportPeriods = ["Training", "OOS", "Holdout", "Paper"];
const reportMetrics = [
 ["initial_balance","سرمایه اولیه"], ["final_balance","موجودی نهایی"], ["net_profit","سود خالص"],
 ["return_pct","بازده %"], ["gross_profit","سود ناخالص"], ["gross_loss","زیان ناخالص"],
 ["profit_factor","Profit Factor"], ["max_drawdown","افت سرمایه"], ["max_drawdown_pct","افت %"],
 ["recovery_factor","Recovery Factor"], ["trades","تعداد معامله"], ["win_rate","برد %"],
 ["average_win","میانگین برد"], ["average_loss_magnitude","میانگین قدرمطلق باخت"], ["expectancy","Expectancy"],
 ["sharpe_ratio","Sharpe"], ["sortino_ratio","Sortino"], ["calmar_ratio","Calmar"], ["losing_streak","زیان متوالی"]
];
let reportJob, reportId, reportOffset = 0, reportSequence = 0, reportBusy = false;
const reportPath = job => "jobs/" + encodeURIComponent(job) + "/report";
const reportValue = value => value == null ? "N/A" : oosNum(value);
const reportDate = value => value == null ? "—" : oosDate(value);

function reportSection(parent, title, expanded = false) {
 const section = el("details", "", "report-section");
 section.open = expanded;
 section.append(el("summary", title));
 parent.append(section);
 return section;
}

function reportJson(parent, title, value) {
 if (value == null) return;
 const section = reportSection(parent, title);
 section.append(el("pre", JSON.stringify(value, null, 2), "meta"));
}

function reportBars(parent, title, rows) {
 if (!rows.length) return;
 const plot = el("div", "", "report-bars");
 plot.append(el("h4", title));
 const peak = Math.max(...rows.map(([, value]) => Math.abs(value)), 1e-9);
 for (const [name, value] of rows) {
  const track = el("div", "", "report-track");
  const bar = el("span", "", value < 0 ? "negative" : "positive");
  bar.style.width = 100 * Math.abs(value) / peak + "%";
  track.append(bar);
  plot.append(el("span", name), track, el("span", reportValue(value)));
 }
 parent.append(plot);
}

function reportRiskPlot(parent, observations) {
 if (!observations.length) return;
 const ns = "http://www.w3.org/2000/svg";
 const svg = document.createElementNS(ns, "svg");
 svg.setAttribute("viewBox", "0 0 640 220");
 svg.setAttribute("role", "img");
 svg.setAttribute("aria-label", "Risk and return by period");
 const draw = (tag, attrs, value) => {
  const item = document.createElementNS(ns, tag);
  for (const [key, val] of Object.entries(attrs)) item.setAttribute(key, val);
  if (value) item.textContent = value;
  svg.append(item);
 };
 const dd = Math.max(...observations.map(([, risk]) => risk), 1);
 const low = Math.min(0,...observations.map(([, , ret]) => ret));
 const high = Math.max(0,...observations.map(([, , ret]) => ret));
 const y = ret => 180 - 145 * (ret-low) / (high-low || 1);
 draw("line", {x1:80,y1:y(0),x2:560,y2:y(0),stroke:"currentColor",opacity:.5});
 draw("line", {x1:80,y1:30,x2:80,y2:180,stroke:"currentColor",opacity:.5});
 draw("text", {x:480,y:210,fill:"currentColor"}, "Drawdown %");
 draw("text", {x:10,y:22,fill:"currentColor"}, "Return %");
 for (const [index,[period,risk,ret]] of observations.entries()) {
  const x = 80 + 460*risk/dd;
  draw("circle",{cx:x,cy:y(ret),r:5,fill:["#2475ac","#40845d","#8b63ac","#bb6a29"][index]});
  draw("text",{x:x+8,y:y(ret)-6,fill:"currentColor","font-size":13},period);
 }
 parent.append(el("h4","ریسک و بازده هر بازه"),svg);
}

function reportComparison(parent, periods) {
 const section = reportSection(parent, "مقایسه عملکرد", true);
 const rows = reportMetrics.map(([key, title]) => [title, ...reportPeriods.map(period => reportValue(periods[period]?.metrics[key]))]);
 robTableWrap(section, ["شاخص", ...reportPeriods], rows);
 const observations = reportPeriods.filter(period => periods[period]);
 for (const period of observations) {
  const {metrics, equity} = periods[period];
  if (equity.length > 1) {
   oosCurve(section, equity, period + " · Equity");
   if (metrics.initial_balance > 0) {
    const normalized = equity.map(point => ({time:point.time, equity:100 * (point.equity / metrics.initial_balance - 1)}));
    oosCurve(section, normalized, period + " · Equity change %");
   }
  }
 }
 for (const [key, title] of [["return_pct","بازده هر بازه %"],["max_drawdown_pct","افت هر بازه %"],["profit_factor","Profit Factor"]]) {
  const values = observations.map(period => [period, periods[period].metrics[key]]).filter(([, value]) => Number.isFinite(value));
  reportBars(section, title, values);
 }
 const riskReturn = observations.map(period => [period,periods[period].metrics.max_drawdown_pct,periods[period].metrics.return_pct])
  .filter(([,risk,ret]) => Number.isFinite(risk) && Number.isFinite(ret));
 reportRiskPlot(section,riskReturn);
 const months = observations.flatMap(period => Object.entries(periods[period].monthly_equity_change).map(([month, value]) => [period+" · "+month, value]));
 reportBars(section, "تغییر ماهانه Equity بر مبنای نمونه‌های ثبت‌شده", months);
 const trades = observations.flatMap(period => [["wins","برد"],["losses","باخت"]].filter(([key]) => Number.isFinite(periods[period].metrics[key])).map(([key,title]) => [period+" · "+title, periods[period].metrics[key]]));
 reportBars(section, "توزیع تعداد معاملات", trades);
}

function reportShow(bundle) {
 const report = bundle.payload, host = $("report-result");
 const dataset = report.sources.historical_data;
 const paper = report.sources.forward_paper;
 host.replaceChildren(el("h3", report.job.name + " · " + dataset.symbol), el("p", "نتیجهٔ علمی " + label(report.decision) + " · " + report.terminal_stage),
  el("p", "Job " + report.job_id + " · تولید " + reportDate(bundle.created_at), "meta"),
  el("p", "SHA256 " + bundle.sha256, "meta"));
 if (paper) host.append(el("p", papMode(paper.mode) + " · " + paper.processed_days + "/" + paper.planned_days + " روز" + (paper.stopped ? " · متوقف‌شده" : "")));
 if (Object.keys(report.reasons).length) reportJson(host, "دلایل تصمیم", report.reasons);

 const timeline = reportSection(host, "مسیر پژوهش و منشأ بسته‌ها", true);
 const stageRows = [...report.timeline, {phase:11,title:"Final Report",status:"completed",decision:bundle.decision,
  completed_at:bundle.created_at,package_id:bundle.id,sha256:bundle.sha256}];
 const diagram = el("ol", "", "report-timeline");
 for (const stage of stageRows) {
  const item = el("li", stage.phase + " · " + stage.title);
  item.dataset.decision = stage.decision || "not_run";
  diagram.append(item);
 }
 timeline.append(diagram);
 robTableWrap(timeline, ["فاز", "مرحله", "وضعیت", "تصمیم", "شروع UTC", "پایان UTC", "تلاش", "مقصد", "بسته", "SHA256"],
  stageRows.map(x => [x.phase,x.title,x.status === "not_run" ? "در مسیر منتخب اجرا نشده" : label(x.status),
   x.decision ? label(x.decision) : "N/A",reportDate(x.started_at),reportDate(x.completed_at),x.attempt,x.sent_to,x.package_id,x.sha256]));
 const quality = reportSection(host, "کیفیت داده و استقلال بازه‌ها");
 reportJson(quality, "Research و Holdout رزروشده", dataset.partitions);
 reportJson(quality, "Training و OOS", report.sources.backtest_quality?.quality);
 reportJson(quality, "Holdout ارزیابی‌شده", report.sources.final_validation?.quality);
 reportJson(quality, "استقلال Holdout", report.sources.final_validation?.independence);
 reportJson(quality, "Forward Paper", report.sources.forward_paper?.quality);
 const strategy = reportSection(host, "مشخصات استراتژی و سناریو");
 strategy.append(el("p", "سناریوی نهایی " + reportValue(report.scenario_id)));
 reportJson(strategy, "قواعد استراتژی و فضای جست‌وجو", report.sources.strategy_configuration);
 reportJson(strategy, "پارامترهای نامزد", report.parameters);
 reportJson(strategy, "محیط اجرای قفل‌شده", report.execution);
 const optimization = reportSection(host, "Optimization و انتخاب نامزد");
 reportJson(optimization, "خلاصه Optimization", report.sources.optimization?.summary);
 reportJson(optimization, "معیارها و شمارش نامزدها", report.sources.scenario_selection);
 reportJson(optimization, "رهبران رتبه‌بندی", report.method_leaders);
 reportJson(optimization, "جایگاه سناریوی نهایی", report.candidate_rankings);
 reportJson(optimization, "قاعده انتخاب نهایی", report.sources.robustness?.nomination_rule);
 reportComparison(host, report.periods);
 const robustness = reportSection(host, "Robustness");
 reportJson(robustness, "معیارها و آستانه‌های آزمون", report.sources.robustness?.thresholds);
 if (report.robustness_tests) {
  const tests = report.robustness_tests.tests;
  for (const [key, value] of Object.entries(tests)) reportJson(robustness, key + " · " + (value.passed ? "Passed" : "Failed"), value);
  reportBars(robustness, "حفظ سود در سناریوهای هزینه %", (tests.cost?.profiles || []).map((p,i) => [String(i+1),p.retention_pct]).filter(([,v])=>Number.isFinite(v)));
  const monte = tests.monte_carlo;
  reportBars(robustness, "صدک‌های بازده Monte Carlo %", [["P05",monte?.p05_return_pct],["P50",monte?.median_return_pct],
   ["P95",monte?.p95_return_pct]].filter(([,v])=>Number.isFinite(v)));
 } else robustness.append(el("p","آزمون سناریوی نهایی در این مسیر ثبت نشده است."));
 reportJson(host, "Forward / Paper · شواهد، هزینه و وضعیت تکمیل", report.sources.forward_paper);
 const risks = reportSection(host, "ریسک‌ها و محدودیت شواهد", true);
 const list = el("ul", "");
 for (const item of report.limitations) list.append(el("li", item));
 risks.append(list);
 $("report-exports").hidden = false;
 $("report-ledger").hidden = !report.sources.final_validation && !report.sources.forward_paper;
 $("report-period").value = report.sources.forward_paper ? "Paper" : "Holdout";
 for (const fmt of ["json","csv"]) $("report-"+fmt).href = base + reportPath(reportJob) + "/export?format=" + fmt;
 if (!$("report-ledger").hidden) reportTrades();
}

function reportRender(stage) {
 const job = current.job.id;
 if (job !== reportJob) {
  reportJob = job;
  reportId = null;
  reportOffset = 0;
  ++reportSequence;
  $("report-result").replaceChildren();
  $("report-exports").hidden = true;
  $("report-ledger").hidden = true;
 }
 const source = stage.incoming[0], saved = stage.outgoing[0];
 $("report-start").disabled = reportBusy || !source || !!saved;
 $("report-message").textContent = saved ? "گزارش ذخیره شده است." : source ? "بستهٔ پایانی آمادهٔ تولید گزارش است." : "بستهٔ پایانی پژوهش را به این داشبورد ارسال کنید.";
 if (saved?.archived) {
  reportId = null;
  ++reportSequence;
  $("report-result").replaceChildren();
  $("report-exports").hidden = true;
  $("report-ledger").hidden = true;
  $("report-message").textContent = "گزارش در بایگانیِ نمای شماست. از بخش «بایگانی من» آن را بازگردانید.";
  return;
 }
 if (saved && reportId !== saved.id) {
  reportId = saved.id;
  reportShow(saved);
 }
}

async function reportTrades() {
 const job = reportJob, sequence = ++reportSequence, period = $("report-period").value;
 try {
  const data = await api(reportPath(job) + "/trades/" + period + "?offset=" + reportOffset + "&limit=50");
  if (job !== reportJob || sequence !== reportSequence) return;
  const host = $("report-trades");
  host.replaceChildren();
  robTableWrap(host, ["ورود UTC","خروج UTC","جهت","Entry","Exit","SL","TP","Lots","ریسک هدف","موجودی ورود","P/L","دلیل خروج"],
   data.rows.map(t => [reportDate(t.entry_time),reportDate(t.exit_time),t.side,t.entry_price,t.exit_price,t.sl,t.tp,t.lots,t.risk_target,t.balance_at_entry,t.net_profit,t.reason]));
  $("report-page").textContent = data.count ? (reportOffset+1)+"–"+Math.min(reportOffset+50,data.count)+" / "+data.count : "معامله ثبت نشده";
  $("report-prev").disabled = reportOffset === 0;
  $("report-next").disabled = reportOffset+50 >= data.count;
 } catch (error) {
  if (sequence === reportSequence) $("report-message").textContent = error.message;
 }
}

$("report-start").onclick = async () => {
 const job = reportJob;
 reportBusy = true;
 $("report-start").disabled = true;
 $("report-message").textContent = "در حال بررسی منشأ و ساخت گزارش…";
 try {
  await api(reportPath(job)+"/start",{});
  const data = await api("jobs/"+encodeURIComponent(job));
  if (reportJob === job) { current = data; render(); }
 } catch (error) {
  if (reportJob === job) $("report-message").textContent = error.message;
 } finally {
  reportBusy = false;
  if (reportJob === job && !reportId) $("report-start").disabled = false;
 }
};
$("report-period").onchange = () => { reportOffset=0; reportTrades(); };
$("report-prev").onclick = () => { reportOffset=Math.max(0,reportOffset-50); reportTrades(); };
$("report-next").onclick = () => { reportOffset+=50; reportTrades(); };
$("report-print").onclick = () => {
 const closed = [...$("report-result").querySelectorAll("details:not([open])")];
 closed.forEach(section => { section.open = true; });
 window.print();
 closed.forEach(section => { section.open = false; });
};
