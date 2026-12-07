<script lang="ts">
  import { page } from '$app/state';
  import { api, type Instrument, type PriceRow } from '#lib/api.ts';
  import LineChart, { type Marker, type Series } from '#lib/charts/LineChart.svelte';
  import DecimalInput from '#lib/DecimalInput.svelte';
  import { formatDate, formatMoney, formatNumber, formatPercent, toNumber, today } from '#lib/format.ts';
  import Icon from '#lib/Icon.svelte';
  import { label, loadMeta, meta } from '#lib/meta.svelte.ts';
  import Money from '#lib/Money.svelte';
  import PeriodPicker from '#lib/PeriodPicker.svelte';
  import PriceSourceField from '#lib/PriceSourceField.svelte';
  import { shortDate, sourceLabel, STATUS_LABELS, when, type Chain, type Fetch } from '#lib/priceSources.ts';

  let instrument = $state<Instrument | null>(null);
  let prices = $state<PriceRow[]>([]);
  let form = $state<Instrument | null>(null);
  let priceForm = $state<{ date: string; close: string } | null>(null);
  let error = $state('');
  let saved = $state(false);
  let syncing = $state(false);
  let syncInfo = $state('');
  let sources = $state<(Chain & { fetches: Record<string, Fetch> }) | null>(null);

  interface ViewTrade {
    id: number;
    account_id: number;
    account: string;
    date: string;
    type: string;
    quantity: string;
    price: string | null;
    amount: string;
    fees: string;
    taxes: string;
    note: string;
  }
  interface View {
    holding: {
      quantity: string;
      value: string;
      cost: string;
      gain: string;
      gain_pct: string | null;
      realized: string;
      income: string;
      price: string | null;
      price_date: string | null;
      accounts: { account_id: number; account: string; quantity: string; cost: string; value: string | null }[];
    } | null;
    trades: ViewTrade[];
    prices: { date: string; close: string | null }[];
    values: { date: string; value: string; invested: string }[];
    returns: { gain: string; plain: Plain | null } | null;
    year: Plain | null;
  }
  /** gain and return without extrapolation; `since` = first purchase inside the span */
  interface Plain {
    gain: string;
    return: string | null;
    since: string | null;
  }
  let view = $state<View | null>(null);
  let period = $state('1Y');
  let chart = $state<'price' | 'value'>('price');
  let allTrades = $state(false);
  const TRADE_LIMIT = 10;
  let allPrices = $state(false);

  function sourceSummary(): string {
    if (!instrument) return '';
    const latest = prices[0] ? `zuletzt ${formatDate(prices[0].date)}` : 'noch keine Kurse';
    if (instrument.price_source === 'manual') return `von Hand · ${latest}`;
    if (instrument.price_source === 'auto') return `automatisch · ${latest}`;
    return `nur ${sourceLabel(instrument.price_source)} · ${latest}`;
  }

  $effect(() => {
    const id = page.params.id;
    const p = period;
    api
      .get<View>(`/api/instruments/${id}/view?period=${p}`)
      .then((v) => (view = v))
      .catch(() => (view = null));
  });

  const UP = ['buy', 'deliver_in'];
  const DOWN = ['sell', 'deliver_out'];
  const qty = (v: string) => `${formatNumber(v)} ${instrument?.unit === 'g' ? 'g' : 'Stk.'}`;
  const markers = $derived<Marker[]>(
    (view?.trades ?? [])
      .filter((t) => UP.includes(t.type) || DOWN.includes(t.type))
      .map((t) => ({
        date: t.date,
        kind: UP.includes(t.type) ? 'up' : 'down',
        label: `${label(meta.value?.trade_types, t.type)} ${qty(t.quantity)}${t.price ? ` zu ${formatMoney(t.price, instrument?.currency ?? 'EUR')}` : ''}`
      }))
  );
  const priceSeries = $derived<Series[]>([
    { key: 'close', label: 'Kurs', color: 'var(--series-1)', points: (view?.prices ?? []).map((p) => ({ date: p.date, value: p.close === null ? null : toNumber(p.close) })) }
  ]);
  const valueSeries = $derived<Series[]>([
    { key: 'value', label: 'Wert', color: 'var(--series-4)', points: (view?.values ?? []).map((p) => ({ date: p.date, value: toNumber(p.value) })) },
    { key: 'invested', label: 'Eingesetzt', color: 'var(--muted)', dashed: true, points: (view?.values ?? []).map((p) => ({ date: p.date, value: toNumber(p.invested) })) }
  ]);
  const hasValues = $derived((view?.values.length ?? 0) > 0);
  const showChart = $derived(chart === 'value' && hasValues ? 'value' : 'price');
  const priceChange = $derived.by(() => {
    const pts = (view?.prices ?? []).filter((p) => p.close !== null);
    if (pts.length < 2) return null;
    return toNumber(pts[pts.length - 1].close) / toNumber(pts[0].close) - 1;
  });
  const multiAccount = $derived(new Set((view?.trades ?? []).map((t) => t.account_id)).size > 1);
  const shownTrades = $derived(allTrades ? (view?.trades ?? []) : (view?.trades ?? []).slice(0, TRADE_LIMIT));
  const costs = (t: ViewTrade) => toNumber(t.fees) + toNumber(t.taxes);
  const pct = (v: string | number | null | undefined) => (v === null || v === undefined ? '–' : formatPercent(toNumber(v) * 100));

  async function syncPrices(full = false) {
    if (!instrument) return;
    syncing = true;
    syncInfo = '';
    error = '';
    try {
      const res = await api.post<{ updated: number }>(`/api/prices/instruments/${instrument.id}?full=${full}`);
      syncInfo = res.updated ? `${res.updated} Kurse geladen.` : 'Keine neuen Kurse.';
      await load();
      await reloadView();
    } catch (e) {
      error = (e as Error).message;
      await load();
    } finally {
      syncing = false;
    }
  }

  async function reloadView() {
    if (instrument) view = await api.get<View>(`/api/instruments/${instrument.id}/view?period=${period}`);
  }

  async function load() {
    await loadMeta();
    const id = page.params.id;
    instrument = (await api.get<Instrument[]>('/api/instruments')).find((i) => String(i.id) === id) ?? null;
    if (!instrument) {
      error = 'Wertpapier nicht gefunden';
      return;
    }
    form = { ...instrument, details: { ...instrument.details } };
    [prices, sources] = await Promise.all([
      api.get<PriceRow[]>(`/api/instruments/${id}/prices?limit=50`),
      api.get<Chain & { fetches: Record<string, Fetch> }>(`/api/prices/instruments/${id}/fetches`)
    ]);
  }

  $effect(() => {
    void page.params.id;
    load();
  });

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (!form || !instrument) return;
    error = '';
    saved = false;
    try {
      const key = (i: Instrument) => JSON.stringify([i.price_source, i.price_symbol, i.isin, i.details?.yahoo_symbol]);
      const symbolChanged = key(form) !== key(instrument);
      instrument = await api.put<Instrument>(`/api/instruments/${instrument.id}`, form);
      saved = true;
      if (symbolChanged && instrument.price_source !== 'manual') await syncPrices(true);
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function savePrice(event: SubmitEvent) {
    event.preventDefault();
    if (!priceForm || !instrument) return;
    try {
      await api.post(`/api/instruments/${instrument.id}/prices`, priceForm);
      priceForm = null;
      await load();
      await reloadView();
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function removePrice(p: PriceRow) {
    if (!instrument || !confirm('Kurs löschen?')) return;
    await api.del(`/api/instruments/${instrument.id}/prices/${p.id}`);
    await load();
    await reloadView();
  }
</script>

<svelte:head><title>{instrument?.name ?? 'Wertpapier'} – Finanzen</title></svelte:head>

<div class="stack">
  <button class="back link" onclick={() => history.back()}>← zurück</button>
  {#if error}<p class="error">{error}</p>{/if}
  {#if form && instrument}
    <header class="title">
      <h1>{instrument.name}</h1>
      <p class="muted small">
        {[label(meta.value?.instrument_kinds, instrument.kind), instrument.isin, instrument.wkn ? `WKN ${instrument.wkn}` : ''].filter(Boolean).join(' · ')}
        {#if instrument.isin && !['crypto', 'stak'].includes(instrument.kind)}
          · <a href="/api/instruments/{instrument.id}/details-page" target="_blank" rel="noopener noreferrer">Deutsche Börse ↗</a>
        {/if}
      </p>
    </header>

    {#if view?.holding}
      {@const h = view.holding}
      <section class="card stack">
        <div class="kpis">
          <div><span class="muted">Bestand</span><strong>{qty(h.quantity)}</strong></div>
          <div><span class="muted">Wert</span><strong><Money value={h.value} cents={false} /></strong></div>
          <div><span class="muted">Einstand</span><strong><Money value={h.cost} cents={false} /></strong></div>
          <div>
            <span class="muted">Kursgewinn</span>
            <strong><Money value={h.gain} cents={false} colored /></strong>
            {#if h.gain_pct !== null}<span class="small" class:pos={toNumber(h.gain) > 0} class:neg={toNumber(h.gain) < 0}>{pct(h.gain_pct)}</span>{/if}
          </div>
          {#if view.year}
            <div>
              <span class="muted">{view.year.since ? `Seit ${formatDate(view.year.since)}` : 'Letzte 12 Monate'}</span>
              <strong><Money value={view.year.gain} cents={false} colored /></strong>
              {#if view.year.return !== null}<span class="small" class:pos={toNumber(view.year.return) > 0} class:neg={toNumber(view.year.return) < 0}>{pct(view.year.return)}</span>{/if}
            </div>
          {/if}
          {#if h.price}
            <div>
              <span class="muted">Kurs</span><strong><Money value={h.price} currency={instrument.currency} /></strong>
              {#if h.price_date}<span class="muted small">{formatDate(h.price_date)}</span>{/if}
            </div>
          {/if}
        </div>
        {#if toNumber(h.realized) !== 0 || toNumber(h.income) !== 0 || h.accounts.length > 1}
          <p class="muted small facts">
            {#if toNumber(h.realized) !== 0}<span>Realisiert <Money value={h.realized} colored /></span>{/if}
            {#if toNumber(h.income) !== 0}<span>Ausschüttungen <Money value={h.income} /></span>{/if}
            {#if h.accounts.length > 1}
              {#each h.accounts as a (a.account_id)}
                <span><a href="/konten/{a.account_id}">{a.account}</a>: {qty(a.quantity)}{#if a.value} · <Money value={a.value} cents={false} />{/if}</span>
              {/each}
            {/if}
          </p>
        {/if}
      </section>
    {/if}

    {#if view && view.prices.length > 1}
      <section class="card stack">
        <div class="row head">
          {#if hasValues}
            <div class="seg" role="radiogroup" aria-label="Diagramm">
              <button role="radio" aria-checked={showChart === 'price'} class:active={showChart === 'price'} onclick={() => (chart = 'price')}>Kurs</button>
              <button role="radio" aria-checked={showChart === 'value'} class:active={showChart === 'value'} onclick={() => (chart = 'value')}>Wert</button>
            </div>
          {:else}
            <h2>Kurs</h2>
          {/if}
          <PeriodPicker bind:value={period} />
        </div>
        {#if showChart === 'price'}
          <LineChart series={priceSeries} format={(v) => formatMoney(v, instrument?.currency ?? 'EUR', v < 100)} {markers} ariaLabel="Kursverlauf" />
          <p class="muted small facts">
            {#if priceChange !== null}<span>Kursentwicklung im Zeitraum <strong class:pos={priceChange > 0} class:neg={priceChange < 0}>{pct(priceChange)}</strong></span>{/if}
            {#if markers.length}<span><i class="tri up"></i> Kauf <i class="tri down"></i> Verkauf</span>{/if}
          </p>
        {:else}
          <LineChart series={valueSeries} format={(v) => formatMoney(v, 'EUR', false)} money area {markers} ariaLabel="Wert der Position" />
          {#if view.returns?.plain}
            {@const r = view.returns.plain}
            <p class="muted small facts">
              <span>
                Gewinn {r.since ? `seit ${formatDate(r.since)}` : 'im Zeitraum'} <strong><Money value={r.gain} cents={false} colored /></strong>
                {#if r.return !== null}(<strong class:pos={toNumber(r.return) > 0} class:neg={toNumber(r.return) < 0}>{pct(r.return)}</strong>){/if}
              </span>
            </p>
          {/if}
        {/if}
      </section>
    {/if}

    {#if view?.trades.length}
      <details class="card fold" open>
        <summary><h2>Transaktionen</h2><span class="muted small">{view.trades.length}</span></summary>
        <div class="table-wrap">
          <table class="trades">
            <thead>
              <tr>
                <th>Datum</th>
                <th>Art</th>
                {#if multiAccount}<th>Konto</th>{/if}
                <th class="r">Menge</th>
                <th class="r opt">Kurs</th>
                <th class="r">Betrag</th>
                <th class="r opt">Kosten</th>
              </tr>
            </thead>
            <tbody>
              {#each shownTrades as t (t.id)}
                <tr>
                  <td class="nowrap">{formatDate(t.date)}</td>
                  <td>
                    <span class="type" class:pos={UP.includes(t.type)} class:neg={DOWN.includes(t.type)}>{label(meta.value?.trade_types, t.type)}</span>
                    {#if t.note}<span class="muted small block note" title={t.note}>{t.note}</span>{/if}
                  </td>
                  {#if multiAccount}<td><a href="/konten/{t.account_id}">{t.account}</a></td>{/if}
                  <td class="r num">{toNumber(t.quantity) ? formatNumber(t.quantity) : ''}</td>
                  <td class="r num opt">{#if t.price}<Money value={t.price} currency={instrument.currency} />{/if}</td>
                  <td class="r num"><Money value={t.amount} /></td>
                  <td class="r num muted opt">{#if costs(t)}<Money value={costs(t)} />{/if}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        <div class="row foot">
          {#if view.trades.length > TRADE_LIMIT}
            <button class="link" onclick={() => (allTrades = !allTrades)}>{allTrades ? 'Weniger zeigen' : `Alle ${view.trades.length} zeigen`}</button>
          {/if}
          <span class="muted small">Ändern und neu erfassen im {#if multiAccount}jeweiligen Konto{:else}<a href="/konten/{view.trades[0].account_id}">Konto {view.trades[0].account}</a>{/if}.</span>
        </div>
      </details>
    {/if}

    <details class="card fold">
      <summary><h2>Kurse</h2><span class="muted small">{sourceSummary()}</span></summary>
      <div class="stack inner">
      <div class="row">
        {#if instrument.price_source !== 'manual'}
          <button class="btn" onclick={() => syncPrices(false)} disabled={syncing}>{syncing ? 'Lädt …' : 'Kurse jetzt laden'}</button>
        {/if}
        <button class="btn" onclick={() => (priceForm = { date: today(), close: '' })}><Icon name="plus" size={18} /> Kurs</button>
      </div>
      {#if syncInfo}<p class="muted small">{syncInfo}</p>{/if}
      {#if instrument.price_source === 'manual'}
        <p class="muted small">Für dieses Wertpapier trägst du die Kurse selbst ein – zum Beispiel den festgesetzten Wert je STAK-Zertifikat. Er gilt bis zum nächsten Eintrag.</p>
      {/if}
      {#if instrument.price_source !== 'manual' && sources}
        <div class="sources">
          <span class="field-label">
            {#if instrument.price_source === 'auto'}Automatisch: Kursquellen in der Reihenfolge aus den <a href="/einstellungen#daten">Einstellungen</a>{:else}Nur diese Kursquelle (änderbar unter Stammdaten){/if}
          </span>
          <table>
            <tbody>
              {#each instrument.price_source === 'auto' ? sources.order : [instrument.price_source] as c (c)}
                {@const f = sources.fetches[c]}
                <tr>
                  <td>
                    {sourceLabel(c)}
                  </td>
                  <td class="muted small">{f?.symbol ?? ''}</td>
                  <td class="small">
                    {#if f}
                      <span class="st {f.status}">{f.status === 'ok' ? `Kurse bis ${shortDate(f.latest_date)}` : STATUS_LABELS[f.status]}</span>
                      {#if f.message && f.status !== 'empty'}<span class="muted block">{f.message}</span>{/if}
                    {:else}
                      <span class="muted">noch nicht gefragt</span>
                    {/if}
                  </td>
                  <td class="r muted small">{f ? when(f.attempted_at) : ''}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
      {#if priceForm}
        <form class="edit" onsubmit={savePrice}>
          <label>Datum <input type="date" bind:value={priceForm.date} required /></label>
          <label>Kurs <DecimalInput bind:value={priceForm.close} suffix={instrument.currency === 'EUR' ? '€' : ''} required /></label>
          <div class="row">
            <button class="btn primary" type="submit">Speichern</button>
            <button class="btn" type="button" onclick={() => (priceForm = null)}>Abbrechen</button>
          </div>
        </form>
      {/if}
      {#if prices.length === 0}
        <p class="muted">Noch keine Kurse.</p>
      {:else}
        <table>
          <tbody>
            {#each allPrices ? prices : prices.slice(0, 10) as p (p.id)}
              <tr>
                <td>{formatDate(p.date)}</td>
                <td class="muted small">{sourceLabel(p.source)}</td>
                <td class="r"><Money value={p.close} currency={instrument.currency} /></td>
                <td class="r"><button class="btn icon danger" aria-label="Kurs löschen" onclick={() => removePrice(p)}><Icon name="trash" size={16} /></button></td>
              </tr>
            {/each}
          </tbody>
        </table>
        {#if prices.length > 10}
          <button class="link" onclick={() => (allPrices = !allPrices)}>{allPrices ? 'Weniger zeigen' : 'Mehr Kurse zeigen'}</button>
        {/if}
      {/if}
      </div>
    </details>

    <details class="card fold">
      <summary><h2>Stammdaten und Kursquelle</h2></summary>
      <form class="stack inner" onsubmit={save}>
      <div class="grid">
        <label class="wide">Name <input bind:value={form.name} required /></label>
        <label>
          Art
          <select bind:value={form.kind}>
            {#each meta.value?.instrument_kinds ?? [] as k (k.key)}<option value={k.key}>{k.label}</option>{/each}
          </select>
        </label>
        <label>ISIN <input bind:value={form.isin} maxlength="12" /></label>
        <label>WKN <input bind:value={form.wkn} maxlength="6" /></label>
        <label>Währung <input bind:value={form.currency} maxlength="3" /></label>
        <label>
          Einheit
          <select bind:value={form.unit}>
            {#each meta.value?.units ?? [] as u (u.key)}<option value={u.key}>{u.label}</option>{/each}
          </select>
        </label>
        <PriceSourceField bind:source={form.price_source} bind:symbol={form.price_symbol} bind:details={form.details} query={form.isin || form.name} />
        {#if form.kind === 'metal'}
          <label>Feingehalt <DecimalInput bind:value={form.details.fineness} placeholder="0,9999" /></label>
          <label>
            Kurs bezieht sich auf
            <select bind:value={form.details.price_unit}>
              <option value="oz">Feinunze</option>
              <option value="g">Gramm</option>
            </select>
          </label>
        {/if}
      </div>
      <div class="row">
        <button class="btn primary" type="submit">Speichern</button>
        {#if saved}<span class="muted">Gespeichert.</span>{/if}
      </div>
      </form>
    </details>
  {/if}
</div>

<style>
  .title h1 {
    margin: 0;
  }
  .title p {
    margin: 2px 0 0;
  }
  .kpis {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(130px, 100%), 1fr));
    gap: 12px;
  }
  .kpis div {
    display: grid;
    align-content: start;
  }
  .kpis span.muted {
    font-size: 0.85rem;
  }
  .kpis strong {
    font-size: 1.2rem;
    font-variant-numeric: tabular-nums;
  }
  .facts {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 18px;
  }
  .facts strong {
    color: var(--text);
  }
  .pos {
    color: var(--pos);
  }
  .neg {
    color: var(--neg);
  }
  .facts strong.pos {
    color: var(--pos);
  }
  .facts strong.neg {
    color: var(--neg);
  }
  .head {
    flex-wrap: wrap;
    gap: 8px;
  }
  .seg {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
  }
  .seg button {
    font: inherit;
    font-size: 0.9rem;
    border: 0;
    background: var(--surface);
    color: var(--text);
    padding: 6px 14px;
    cursor: pointer;
  }
  .seg button + button {
    border-left: 1px solid var(--border);
  }
  .seg button.active {
    background: var(--accent-soft);
    color: var(--accent-strong);
    font-weight: 600;
  }
  .tri {
    display: inline-block;
    width: 0;
    height: 0;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    margin: 0 2px 0 6px;
  }
  .tri.up {
    border-bottom: 9px solid var(--pos);
  }
  .tri.down {
    border-top: 9px solid var(--neg);
  }
  .fold summary {
    display: flex;
    align-items: baseline;
    gap: 10px;
    cursor: pointer;
    list-style: none;
  }
  .fold summary::-webkit-details-marker {
    display: none;
  }
  .fold summary::before {
    content: '›';
    display: inline-block;
    width: 1em;
    color: var(--muted);
    transition: transform 0.15s;
  }
  .fold[open] summary::before {
    transform: rotate(90deg);
  }
  .fold summary h2 {
    margin: 0;
    font-size: 1.15rem;
  }
  .fold[open] > summary {
    margin-bottom: 12px;
  }
  .inner {
    min-width: 0;
  }
  .table-wrap {
    overflow-x: auto;
  }
  th {
    font-weight: 500;
    font-size: 0.85rem;
    color: var(--muted);
    text-align: left;
    padding: 4px;
  }
  th.r {
    text-align: right;
  }
  .trades td {
    padding: 7px 4px;
    vertical-align: top;
  }
  .trades tr:first-child td {
    border-top: 1px solid var(--border);
  }
  .num {
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .nowrap {
    white-space: nowrap;
  }
  .note {
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  @media (max-width: 560px) {
    .trades .opt {
      display: none;
    }
  }
  .foot {
    justify-content: space-between;
    flex-wrap: wrap;
    margin-top: 8px;
  }
  .link {
    background: none;
    border: 0;
    color: var(--accent);
    font: inherit;
    font-size: 0.9rem;
    cursor: pointer;
    padding: 0;
    text-align: left;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 12px;
  }
  .wide {
    grid-column: 1 / -1;
  }
  .field {
    display: grid;
    gap: 4px;
  }
  .field-label {
    font-size: 0.9rem;
    color: var(--muted);
  }
  .head {
    justify-content: space-between;
  }
  .head h2 {
    margin: 0;
  }
  .small {
    font-size: 0.85rem;
    margin: 0;
  }
  .edit {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 12px;
    align-items: end;
    padding: 12px;
    background: var(--surface-2);
    border-radius: 10px;
  }
  table {
    width: 100%;
    border-collapse: collapse;
  }
  td {
    padding: 8px 4px;
    border-top: 1px solid var(--border);
  }
  tr:first-child td {
    border-top: 0;
  }
  .r {
    text-align: right;
  }
  .sources {
    display: grid;
    gap: 4px;
  }
  .block {
    display: block;
  }
  .st.ok,
  .st.empty {
    color: var(--pos);
  }
  .st.error {
    color: var(--neg);
  }
  .st.throttled,
  .st.paused {
    color: var(--warn);
  }
  .btn.icon {
    padding: 0;
    width: 36px;
    min-height: 36px;
  }
</style>
