"use strict";
(() => {
  const methods = {
    profit:"Net Profit", drawdown:"Minimum Drawdown", profit_factor:"Profit Factor", win_rate:"Win Rate",
    recovery:"Recovery Factor", expectancy:"Expectancy", sharpe:"Sharpe Ratio", sortino:"Sortino Ratio",
    calmar:"Calmar Ratio", stability:"Equity Stability", ulcer:"Ulcer Index", trades:"Trade Count",
    losing_streak:"Losing Streak", monthly:"Monthly Consistency", weekly:"Weekly Consistency",
    balanced:"Balanced Score", pareto:"Pareto Frontier", neighbors:"Parameter Robustness",
    cost:"Cost Robustness", consensus:"Consensus Ranking"
  };
  const sizing = {initial_risk:"Fixed Initial Risk", equity_risk:"Dynamic Equity Risk", fixed_volume:"Fixed Volume"};
  const defaultWeights = {profit:25, drawdown:25, profit_factor:15, stability:15, trades:5, recovery:15};
  let current = null, rendered = null, ownerJob = null, pending = false;
  function choices(id, options, enabled) {
    for (const [key,label] of Object.entries(options)) {
      const field = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox"; check.value = key; check.checked = enabled(key);
      field.append(check, label);
      $(id).append(field);
    }
  }
  choices("advMethods", methods, key => key !== "cost");
  choices("advSizing", sizing, () => true);
  for (const [method, label] of Object.entries(methods)) {
    if (["balanced","pareto","consensus"].includes(method)) continue;
    const field = document.createElement("label"), number = document.createElement("input");
    number.type = "number"; number.min = 0; number.max = 100;
    number.dataset.method = method; number.value = defaultWeights[method] || 0;
    field.append(label, number); $("advWeights").append(field);
  }
  const checks = id => [...$(id).querySelectorAll("input:checked")].map(input => input.value);
  const numbers = id => $(id).value.split(",").filter(value => value.trim()).map(Number);
  for (const [id,checked] of [["advAll",true],["advClear",false]]) {
    $(id).onclick = () => $("advMethods").querySelectorAll("input").forEach(input => {input.checked = checked;});
  }
  function show(state) {
    current = state;
    const status = state?.status || "idle";
    $("advStatus").textContent = state?.id
      ? [status, state.stage, state.total ? state.done + "/" + state.total : "", state.error].filter(Boolean).join(" · ")
      : "برای یک Optimization تکمیل‌شده با بازه OOS قابل اجراست.";
    $("advProgress").hidden = !state?.total;
    if (state?.total) { $("advProgress").max = state.total; $("advProgress").value = state.done; }
    $("advStart").disabled = pending || job.status !== "finished" || !job.config?.validation_start ||
      ["running","pausing","stopping","paused"].includes(status);
    $("advPause").disabled = pending || status !== "running";
    $("advResume").disabled = pending || !["paused","failed"].includes(status);
    $("advStop").disabled = pending || !["running","pausing","paused","failed"].includes(status);
    for (const id of ["advJson","advCsv","advPrint"]) $(id).disabled = !state?.report;
    if (rendered === state?.id && state?.report) return;
    rendered = state?.report ? state.id : null;
    const table = $("advCompare");
    table.replaceChildren();
    $("advFinalId").replaceChildren();
    $("advFinalCosts").replaceChildren();
    $("advFinalPick").disabled = !state?.report?.selected.length;
    $("advHandoff").hidden = state?.status !== "finished";
    $("advHandoff").textContent = state?.report?.selected.length
      ? "Advanced OOS با موفقیت تکمیل شد. سناریو و هزینه را انتخاب کنید تا به Final Validation ارسال شوند."
      : "Advanced OOS تکمیل شد. سناریویی برای ارسال به آزمون نهایی وجود ندارد.";
    $("advRobustness").textContent = "";
    if (!state?.report) return;
    function append(values, heading=false) {
      const row = table.insertRow();
      for (const value of values) {
        const cell = document.createElement(heading ? "th" : "td");
        cell.textContent = value; row.append(cell);
      }
    }
    $("advRobustness").textContent = "پنجره‌های Walk Forward: "+(state.report.walk_forward || []).length+
      " · سناریوهای Monte Carlo: "+Object.keys(state.report.monte_carlo || {}).length;
    for (const id of state.report.selected) $("advFinalId").add(new Option("#"+id, id));
    fillCosts();
    append(["متد","روش حجم","منتخب","OOS اجراشده","سودآور","میانگین سود OOS ($)","شناسه‌ها"], true);
    for (const item of state.report.comparison) {
      append([methods[item.method],sizing[item.sizing],item.ids.length,item.evaluated,item.profitable,
              fmt(item.mean_oos_profit),item.ids.join(", ")]);
    }
  }
  function fillCosts() {
    const id = Number($("advFinalId").value);
    const select = $("advFinalCosts");
    select.replaceChildren();
    for (const row of current.report.results) {
      if (row.id === id) select.add(new Option(row.costs.join(" / "), JSON.stringify(row.costs)));
    }
  }
  $("advFinalId").onchange = fillCosts;
  $("advFinalPick").onclick = () => {
    location.assign(stageLink("final",job.id,{
      run:current.id,scenario:$("advFinalId").value,costs:$("advFinalCosts").value
    }));
  };
  const path = () => "/" + job.id + "/advanced";
  async function update() {
    if (pending || stage!=="advanced") return;
    if (ownerJob !== job.id) {ownerJob = job.id; show(null);}
    if (job.status !== "finished") {show(null); return;}
    const requested = job.id;
    let state = await api(path()+"?include_report=false");
    if (state.status === "finished") {
      if (current?.id === state.id && current.report) return;
      state = await api(path());
    }
    if (!pending && job.id === requested) show(state);
  }
  async function action(suffix, body) {
    if (pending) return;
    pending = true;
    const requested = job.id;
    show(current);
    try {
      const state = await api(path()+suffix, {method:"POST",
        headers:{"Content-Type":"application/json"}, body:body ? JSON.stringify(body) : undefined});
      if (job.id === requested) show(state);
    } catch (error) {
      $("advStatus").textContent = error.message;
    } finally {pending = false;}
  }
  $("advStart").onclick = () => action("", {
    methods:checks("advMethods"), sizing:checks("advSizing"), scope:$("advScope").value, top:+$("advTop").value,
    walk:$("advWalk").value, train_days:+$("advTrainDays").value, test_days:+$("advTestDays").value,
    monte_carlo_paths:+$("advMonte").value, min_trades:+$("advTrades").value, min_pf:+$("advPF").value, max_drawdown_pct:+$("advDD").value,
    spreads:numbers("advSpread"), slippages:numbers("advSlip"), commissions:numbers("advCommission"),
    weights:Object.fromEntries([...$("advWeights").querySelectorAll("input")].map(input => [input.dataset.method,+input.value]).filter(([,v])=>v))
  });
  for (const [id, command] of [["advPause","pause"],["advResume","resume"],["advStop","stop"]]) {
    $(id).onclick = () => action("/"+current.id+"/"+command);
  }
  $("advJson").onclick = () => download("HPR-advanced-"+current.id+".json",JSON.stringify(current,null,2),"application/json");
  $("advCsv").onclick = () => {
    const columns = ["trades","net_profit","profit_factor","max_drawdown_pct","win_rate"];
    const rows = current.report.results.map(r => [r.id,...r.costs,...columns.map(k=>r.metrics[k]??"")].join(","));
    download("HPR-advanced-"+current.id+".csv",["id,spread,slippage,commission,"+columns.join(","),...rows].join("\n"),"text/csv");
  };
  $("advPrint").onclick = () => window.print();
  (async function pollSelection(){
    try {await update();} catch (error) {$("advStatus").textContent=error.message;}
    setTimeout(pollSelection, current?.status === "running" ? 3000 : 8000);
  })();
})();
