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
  function renderDownload() {
    if (!dataset) return;
    const job = dataset.job;
    const active = job.status === 'running';
    const remaining = Math.max(0, Math.ceil((job.retry_at || 0) - Date.now()/1000));
    const resume = source !== 'csv' && job.status === 'failed' && Number.isFinite(job.start);
    $('historicalLoad').disabled = active || remaining > 0;
    $('historicalResume').hidden = !resume;
    $('historicalResume').disabled = active || remaining > 0;
    $('historicalProgress').hidden = !active && !resume;
    if (active || resume) {
      $('historicalProgress').max = job.total;
      $('historicalProgress').value = job.done;
    }
    const retry = $('historicalRetry');
    retry.hidden = !(remaining || resume || (active && job.phase === 'waiting_retry'));
    if (remaining || (active && job.phase === 'waiting_retry')) {
      const countdown = [Math.floor(remaining/3600), Math.floor(remaining/60)%60, remaining%60].map(n => String(n).padStart(2,'0')).join(':');
      const reason = job.http_status === 429 ? 'محدودیت درخواست منبع (HTTP 429)' : 'اختلال موقت ارتباط با منبع';
      retry.textContent = reason + ' · ' + (job.retry_day || '') + ' · ' +
        (active ? 'تلاش خودکار بعدی: ' : 'امکان ادامه پس از: ') + countdown +
        (active ? ' · تلاش ' + job.retry_attempt + '/' + job.retry_limit : '') + ' · داده‌های قبلی محفوظ‌اند.';
    } else if (resume) {
      retry.textContent = 'دریافت متوقف شده است؛ برای ادامهٔ همان بازه ' +
        dt(job.start) + ' تا ' + dt(job.end) + ' UTC، دکمهٔ ادامه را بزنید. روزهای ذخیره‌شده دوباره دریافت نمی‌شوند.';
    }
  }
  async function refreshHistory() {
    if (polling) return;
    polling = true;
    try {
      dataset = await json('historical/status', {cache:'no-store'});
      const job = dataset.job;
      const active = job.status === 'running';
      if (lastJob === null && job.months) $('historicalMonths').value = String(job.months);
      renderDownload();
      let message = dataset.count ? `${num(dataset.count)} کندل بسته · ${dt(dataset.first)} تا ${dt(dataset.last)} UTC` : 'هنوز داده‌ای بارگذاری نشده است.';
      if (dataset.empty_days.length) message += ` · ${dataset.empty_days.length} روز بدون کندل در منبع`;
      if (active || job.status === 'failed') message += ` · روزهای ذخیره‌شده در بازه: ${job.done}/${job.total}`;
      if (job.status === 'failed') message += ` · خطا: ${job.error}`;
      $('historicalHandoff').hidden = !(dataset.count && ['finished','idle'].includes(job.status));
      $('historicalHandoffText').textContent = job.status === 'finished' ? 'دریافت داده با موفقیت تکمیل شد. داده‌ها آمادهٔ Optimization هستند.' : 'دادهٔ تاریخی ذخیره‌شده آمادهٔ Optimization است.';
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
  async function startDownload(resume = false) {
    $('historicalLoad').disabled = true;
    $('historicalResume').disabled = true;
    try {
      await json('historical/download?months=' + $('historicalMonths').value + '&resume=' + resume, {method:'POST'});
      lastJob = 'running';
      await refreshHistory();
    } catch (error) { await refreshHistory(); $('historicalInfo').textContent = error.message; }
  }
  $('historicalLoad').onclick = () => startDownload(false);
  $('historicalResume').onclick = () => startDownload(true);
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
  setInterval(renderDownload, 1000);
  setInterval(refreshRanking, 3000);
})();
