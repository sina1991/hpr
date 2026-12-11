(() => {
  const panel = $('historicalPanel');
  if (!panel) return;
  const {market, source, root} = panel.dataset;
  $('historicalMarket').value = market;
  $('historicalSource').value = source;
  $('historicalCsv').hidden = source !== 'csv';
  $('historicalLoad').hidden = source === 'csv';
  const switchDataset = () => {
    const market = $('historicalMarket').value;
    const source = $('historicalSource').value;
    const parts = [market === 'EURUSD' ? 'eurusd' : '', source === 'dukascopy' ? '' : source].filter(Boolean);
    const suffix = parts.length ? parts.join('-') + '/' : '';
    window.location.assign(root + suffix);
  };
  $('historicalMarket').onchange = switchDataset;
  $('historicalSource').onchange = switchDataset;
  let dataset = null, lastJob = null, ranking = null, polling = false, comparing = false;

  async function json(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'درخواست ناموفق بود');
    return data;
  }
  function selectRange(downloaded = false) {
    if (!dataset?.count) return;
    const end = new Date(dataset.last * 1000);
    const start = new Date(end);
    start.setUTCHours(0, 0, 0, 0);
    start.setUTCDate(start.getUTCDate() + 1);
    const day = start.getUTCDate();
    start.setUTCDate(1);
    start.setUTCMonth(start.getUTCMonth() - Number($('historicalMonths').value));
    const finalDay = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate();
    start.setUTCDate(Math.min(day, finalDay));
    const lower = downloaded && dataset.job.status === 'finished' ? dataset.job.start : start.getTime() / 1000;
    const upper = downloaded && dataset.job.status === 'finished' ? dataset.job.end : dataset.last;
    $('start').value = iso(Math.max(dataset.first, lower));
    $('end').value = iso(Math.min(dataset.last, upper));
    for (const id of ['start', 'end']) $(id).dispatchEvent(new Event('input', {bubbles:true}));
    updateSelectedRange();
  }
  async function refreshHistory() {
    if (polling) return;
    polling = true;
    try {
      dataset = await json('historical/status', {cache:'no-store'});
      const job = dataset.job;
      const active = job.status === 'running';
      $('historicalLoad').disabled = active;
      $('historicalProgress').hidden = !active;
      if (active) {
        $('historicalProgress').max = job.total;
        $('historicalProgress').value = job.done;
      }
      let message = dataset.count ? `${num(dataset.count)} کندل بسته · ${dt(dataset.first)} تا ${dt(dataset.last)} UTC` : 'هنوز داده‌ای بارگذاری نشده است.';
      if (dataset.empty_days.length) message += ` · ${dataset.empty_days.length} روز بدون کندل در منبع`;
      if (active) message += ` · دریافت: ${job.done}/${job.total} روز`;
      if (job.status === 'failed') message += ` · خطا: ${job.error}`;
      if (job.status === 'finished' && lastJob === 'running') {
        selectRange(true);
        window.dispatchEvent(new Event('hpr-historical-loaded'));
        await status();
      }
      if (lastJob === null && dataset.count && !$('start').dataset.preferenceSet) selectRange();
      lastJob = job.status;
      $('historicalInfo').textContent = message;
    } catch (error) {
      $('historicalInfo').textContent = error.message;
    } finally { polling = false; }
  }
  $('historicalSelect').onclick = () => selectRange();
  $('historicalMonths').onchange = () => selectRange();
  $('historicalLoad').onclick = async () => {
    $('historicalLoad').disabled = true;
    try {
      await json('historical/download?months=' + $('historicalMonths').value, {method:'POST'});
      lastJob = 'running';
      await refreshHistory();
    } catch (error) { $('historicalInfo').textContent = error.message; $('historicalLoad').disabled = false; }
  };
  $('historicalImport').onclick = async () => {
    const file = $('historicalFile').files[0];
    if (!file || !$('historicalConfirm').checked) {
      $('historicalInfo').textContent = 'فایل و تأیید نماد، M1 و UTC الزامی است.';
      return;
    }
    $('historicalImport').disabled = true;
    try {
      dataset = await json('historical/import', {method:'POST', headers:{'Content-Type':'text/csv'}, body:file});
      await refreshHistory();
      selectRange();
      await status();
      window.dispatchEvent(new Event('hpr-historical-loaded'));
    } catch (error) { $('historicalInfo').textContent = error.message; }
    finally { $('historicalImport').disabled = false; }
  };
  async function refreshRanking() {
    if (comparing) return;
    comparing = true;
    try {
      const data = await json('historical/compare', {cache:'no-store'});
      $('historicalCompare').disabled = data.status === 'running';
      if (data.status === 'idle') return;
      $('historicalCompareStatus').textContent = `${data.done}/${data.total} · ${data.status}${data.error ? ' · '+data.error : ''}`;
      if (data.rows) {
        ranking = data;
        table('historicalRank', ['استراتژی','وضعیت','معاملات','سود خالص ($)','Win Rate %','Profit Factor','Drawdown ($)'], data.rows.map(row => [strategyLabel(row.strategy), row.reason ?? row.status, num(row.metrics?.trades), num(row.metrics?.net_profit), num(row.metrics?.win_rate), num(row.metrics?.profit_factor), num(row.metrics?.max_drawdown)]));
        $('historicalCompareExport').disabled = false;
      }
    } catch (error) { $('historicalCompareStatus').textContent = error.message; }
    finally { comparing = false; }
  }
  $('historicalCompare').onclick = async () => {
    if (!$('form').reportValidity() || !$('end').value) return;
    const start = Math.floor(Date.parse($('start').value + 'Z') / 1000);
    const end = Math.floor(Date.parse($('end').value + 'Z') / 1000);
    $('historicalCompare').disabled = true;
    try {
      await json(`historical/compare?start=${start}&end=${end}`, {method:'POST'});
      ranking = null;
      $('historicalRank').replaceChildren();
      $('historicalCompareExport').disabled = true;
      await refreshRanking();
    } catch (error) { $('historicalCompareStatus').textContent = error.message; $('historicalCompare').disabled = false; }
  };
  $('historicalCompareExport').onclick = () => { if (ranking) downloadJSON(ranking, 'hpr-historical-ranking.json'); };
  refreshHistory();
  refreshRanking();
  setInterval(refreshHistory, 3000);
  setInterval(refreshRanking, 3000);
})();
