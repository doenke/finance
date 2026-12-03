<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '#lib/api.ts';
  import DecimalInput from '#lib/DecimalInput.svelte';
  import { formatDate, formatNumber, toNumber } from '#lib/format.ts';
  import Info from '#lib/Info.svelte';
  import Money from '#lib/Money.svelte';
  import { household, loadPersons } from '#lib/persons.svelte.ts';

  type Amounts = Record<'interest' | 'dividends' | 'stock_gains' | 'stock_losses' | 'other_gains' | 'other_losses' | 'vap' | 'withheld', string>;
  interface Settled {
    stock_pot: string;
    other_pot: string;
    taxable_before: string;
    order_used: string;
    taxable: string;
  }
  interface Bank {
    institution: string;
    accounts: { id: number; name: string }[];
    order: string;
    income: Amounts;
    expected: Amounts | null;
    pots_in: { stock: string; other: string };
    pots_out: { stock: string; other: string };
    taxable_before: string;
    order_used: string;
    taxable: string;
    tax_estimate: string;
    withheld: string;
    projected: Settled | null;
    need: string;
    suggestion?: string;
    hints: string[];
  }
  interface Unit {
    key: string;
    label: string;
    person_ids: number[];
    joint: boolean;
    rate: string;
    allowance: string;
    orders_since: number | null;
    orders_total: string;
    order_used: string;
    unused: string;
    banks: Bank[];
    foreign: { accounts: { id: number; name: string }[]; income: Amounts; net: string; allowance_used: string; creditable: string; tax_due: string };
    private_sales: string;
    private_sale_limit: string;
    refund_estimate: string;
    hints: string[];
  }
  interface VapRow {
    year: number;
    account_id: number;
    account: string;
    instrument_id: number;
    instrument: string;
    isin: string | null;
    fund_type: string;
    quantity: string;
    price_start: string;
    price_end: string;
    basis_per_unit: string;
    distribution_per_unit: string;
    vap_per_unit: string;
    vap: string;
    exemption: string;
    taxable: string;
    tax_estimate: string;
    estimate: boolean;
    unit: string;
  }
  interface Harvest {
    unit: string;
    institution: string;
    free: string;
    tax_saved: string;
    positions: { account_id: number; account: string; instrument_id: number; instrument: string; stock: boolean; price: string; held: string; quantity: string; proceeds: string; taxable_gain: string; all: boolean }[];
  }
  interface Overview {
    year: number;
    today: string;
    current: boolean;
    base_rate: string | null;
    allowance_single: string;
    settings: { joint_person_ids: number[]; church: Record<string, string>; base_rates: Record<string, string> };
    units: Unit[];
    vap: { year: number; charged_on: string; base_rate: string | null; rows: VapRow[]; total: string; taxable: string };
    harvest: Harvest[];
    funds: { instrument_id: number; name: string; isin: string | null; fund_type: string; guessed: boolean; exemption: string }[];
    institutions: string[];
    years: number[];
    fund_types: Record<string, string>;
  }

  const thisYear = new Date().getFullYear();
  let year = $state(thisYear);
  let data = $state<Overview | null>(null);
  let error = $state('');
  let loading = $state(false);

  // editing allowance orders of one unit
  let editUnit = $state<string | null>(null);
  let draft = $state<{ institution: string; amount: string | null }[]>([]);
  let saving = $state(false);
  let editError = $state('');

  // settings
  let showSettings = $state(false);
  let joint = $state<number[]>([]);
  let church = $state<Record<string, string>>({});
  let baseRate = $state<string | null>('');

  async function load() {
    loading = true;
    error = '';
    try {
      data = await api.get<Overview>(`/api/tax?year=${year}`);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    loadPersons();
    load();
  });

  function changeYear(y: number) {
    year = y;
    editUnit = null;
    load();
  }

  const n = toNumber;
  const pct = (v: number) => `${formatNumber(v * 100, 1)} %`;
  const future = $derived(!!data && data.year > thisYear);
  const showExpected = $derived(!!data && data.year >= thisYear);

  function usedOf(b: Bank): number {
    return n(b.order_used);
  }
  function expectedOf(b: Bank): number {
    return b.projected ? n(b.projected.taxable_before) : n(b.taxable_before);
  }
  function barParts(b: Bank) {
    const order = n(b.order);
    const used = future ? 0 : n(b.taxable_before);
    const expected = showExpected ? Math.max(used, expectedOf(b)) : used;
    const scale = Math.max(order, expected, 1);
    return {
      used: (used / scale) * 100,
      expected: ((expected - used) / scale) * 100,
      order: (order / scale) * 100,
      over: expected > order
    };
  }

  function startEdit(u: Unit) {
    editUnit = u.key;
    editError = '';
    draft = u.banks.filter((b) => n(b.order) > 0).map((b) => ({ institution: b.institution, amount: String(n(b.order)) }));
    if (!draft.length) draft = [{ institution: u.banks[0]?.institution ?? '', amount: '' }];
  }
  function applySuggestion(u: Unit) {
    editUnit = u.key;
    editError = '';
    draft = u.banks.filter((b) => n(b.suggestion ?? 0) > 0).map((b) => ({ institution: b.institution, amount: String(n(b.suggestion!)) }));
  }
  const draftTotal = $derived(draft.reduce((s, d) => s + n(d.amount ?? 0), 0));

  async function saveOrders(u: Unit) {
    saving = true;
    editError = '';
    try {
      const orders = draft.filter((d) => d.institution.trim() && n(d.amount ?? 0) > 0).map((d) => ({ institution: d.institution.trim(), amount: d.amount }));
      data = await api.put<Overview>('/api/tax/orders', { year, unit: u.key, orders });
      editUnit = null;
    } catch (e) {
      editError = (e as Error).message;
    } finally {
      saving = false;
    }
  }

  function openSettings() {
    if (!data) return;
    joint = [...data.settings.joint_person_ids];
    church = Object.fromEntries(household.persons.map((p) => [String(p.id), data!.settings.church[String(p.id)] ?? '0']));
    baseRate = data.settings.base_rates[String(year)] ?? '';
    showSettings = !showSettings;
  }
  async function saveSettings() {
    if (!data) return;
    editError = '';
    try {
      const rates = { ...data.settings.base_rates };
      if (baseRate) rates[String(year)] = baseRate;
      else delete rates[String(year)];
      await api.put('/api/tax/settings', { joint_person_ids: joint.length === 2 ? joint : [], church, base_rates: rates });
      showSettings = false;
      await load();
    } catch (e) {
      editError = (e as Error).message;
    }
  }
  function toggleJoint(id: number, on: boolean) {
    joint = on ? [...joint.filter((j) => j !== id), id].slice(-2) : joint.filter((j) => j !== id);
  }

  async function setFundType(id: number, value: string) {
    try {
      await api.put(`/api/tax/funds/${id}`, { fund_type: value || null });
      await load();
    } catch (e) {
      error = (e as Error).message;
    }
  }

  const sumIncome = (a: Amounts) => n(a.interest) + n(a.dividends) + n(a.stock_gains) - n(a.stock_losses) + n(a.other_gains) - n(a.other_losses) + n(a.vap);
</script>

<svelte:head><title>Steuern · Finanzen</title></svelte:head>

{#snippet amt(v: string | number, colored = false)}
  {#if n(v)}<Money value={v} {colored} />{:else}<span class="muted">–</span>{/if}
{/snippet}

<div class="stack">
  <div class="row head">
    <h1>Steuern</h1>
    <div class="row">
      <label class="inline">
        Jahr
        <select value={year} onchange={(e) => changeYear(Number((e.currentTarget as HTMLSelectElement).value))}>
          {#each [...(data?.years ?? [thisYear, thisYear + 1])].reverse() as y (y)}<option value={y}>{y}</option>{/each}
        </select>
      </label>
      <button class="btn" onclick={openSettings} aria-expanded={showSettings}>Einstellungen</button>
    </div>
  </div>

  {#if showSettings && data}
    <section class="card stack">
      <h2>Einstellungen</h2>
      <div class="settings">
        <fieldset>
          <legend>Gemeinsam veranlagt (verheiratet)</legend>
          {#each household.persons.filter((p) => !p.archived) as p (p.id)}
            <label class="check"><input type="checkbox" checked={joint.includes(p.id)} onchange={(e) => toggleJoint(p.id, (e.currentTarget as HTMLInputElement).checked)} /> {p.name}</label>
          {/each}
          <span class="muted small">Zwei Personen: ein gemeinsamer Sparer-Pauschbetrag von 2.000 €. Alle anderen haben je 1.000 €.</span>
        </fieldset>
        <fieldset>
          <legend>Kirchensteuer</legend>
          {#each household.persons.filter((p) => !p.archived) as p (p.id)}
            <label class="inline">
              <span class="grow">{p.name}</span>
              <select bind:value={church[String(p.id)]}>
                <option value="0">keine</option>
                <option value="0.09">9 % (u. a. NRW)</option>
                <option value="0.08">8 % (Bayern, Baden-Württemberg)</option>
              </select>
            </label>
          {/each}
        </fieldset>
        <label>
          Basiszins {year}
          <DecimalInput bind:value={baseRate} suffix="%" placeholder={data.base_rate ?? 'noch nicht hinterlegt'} />
          <span class="muted small">Leer lassen für den Wert aus dem BMF-Schreiben{data.base_rate ? ` (${formatNumber(data.base_rate, 2)} %)` : ''}.</span>
        </label>
      </div>
      {#if editError}<p class="error">{editError}</p>{/if}
      <div class="row">
        <button class="btn primary" onclick={saveSettings}>Speichern</button>
        <button class="btn" onclick={() => (showSettings = false)}>Abbrechen</button>
      </div>
    </section>
  {/if}

  {#if error}<p class="error">{error}</p>{/if}

  {#if data}
    {#each data.units as u (u.key)}
      <section class="card stack" aria-busy={loading}>
        <div class="row head">
          <h2>
            Freistellungsaufträge {data.year}{#if data.units.length > 1}{' · '}{u.label}{/if}
            <Info label="So wird gerechnet">
              Der Sparer-Pauschbetrag ({u.joint ? '2.000 € gemeinsam für Ehepartner' : '1.000 € je Person'}, bis 2022: 801 €) lässt sich per Freistellungsauftrag auf die Banken verteilen.
              Je Bank rechnen wir wie die Bank: Zinsen, Dividenden, Gewinne, Vorabpauschale; Aktienverluste nur gegen Aktiengewinne, sonstige Verluste gegen alles,
              Verlusttöpfe gehen ins nächste Jahr. Fonds mit Teilfreistellung. Ein Auftrag gilt weiter, bis du ihn änderst.
              {#if showExpected} „Erwartet“ rechnet bis Jahresende hoch: Zinsen aus dem Zinssatz am Konto oder den Zinsen der letzten 12 Monate, Dividenden wie im Vorjahr, Festgeld bei Fälligkeit, die Vorabpauschale im Januar.
                Der Vorschlag verteilt den Pauschbetrag nach den erwarteten Erträgen (10 % Puffer, Rest auf die Bank mit den meisten Erträgen).{/if}
              Schätzung, keine Steuerberatung.
            </Info>
          </h2>
          <span class="muted small">
            Pauschbetrag <Money value={u.allowance} cents={false} /> · verteilt <Money value={u.orders_total} cents={false} />
            {#if !future} · genutzt <Money value={u.order_used} cents={false} />{/if}
            {#if u.orders_since && u.orders_since < data.year} · gilt seit {u.orders_since}{/if}
          </span>
        </div>

        {#if editUnit === u.key}
          <div class="stack tight">
            {#each draft as d, i (i)}
              <div class="row edit">
                <input list="institutions" bind:value={d.institution} placeholder="Bank" aria-label="Bank" />
                <DecimalInput bind:value={d.amount} suffix="€" />
                <button class="btn" onclick={() => (draft = draft.filter((_, j) => j !== i))} aria-label="Zeile entfernen">✕</button>
              </div>
            {/each}
            <datalist id="institutions">{#each data.institutions as name (name)}<option value={name}></option>{/each}</datalist>
            <div class="row">
              <button class="btn" onclick={() => (draft = [...draft, { institution: '', amount: '' }])}>Bank hinzufügen</button>
              <span class="muted small" class:error={draftTotal > n(u.allowance)}>Zusammen {draftTotal.toLocaleString('de-DE')} € von {n(u.allowance).toLocaleString('de-DE')} €</span>
            </div>
            {#if editError}<p class="error">{editError}</p>{/if}
            <div class="row">
              <button class="btn primary" onclick={() => saveOrders(u)} disabled={saving}>Speichern ab {data.year}</button>
              <button class="btn" onclick={() => (editUnit = null)}>Abbrechen</button>
            </div>
          </div>
        {:else if u.banks.length}
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Bank</th>
                  <th class="r">Auftrag</th>
                  {#if !future}<th class="r">genutzt</th>{/if}
                  {#if showExpected}<th class="r">erwartet</th>{/if}
                  {#if showExpected}<th class="r">Vorschlag</th>{/if}
                  <th class="barcol"><span class="sr">Ausschöpfung</span></th>
                </tr>
              </thead>
              <tbody>
                {#each u.banks as b (b.institution)}
                  {@const bar = barParts(b)}
                  <tr>
                    <td>
                      {b.institution}
                      {#if b.accounts.length}<span class="muted small block">{b.accounts.map((a) => a.name).join(', ')}</span>{/if}
                    </td>
                    <td class="r"><Money value={b.order} cents={false} /></td>
                    {#if !future}<td class="r"><Money value={usedOf(b)} /></td>{/if}
                    {#if showExpected}<td class="r"><Money value={expectedOf(b)} cents={false} /></td>{/if}
                    {#if showExpected}<td class="r" class:changed={n(b.suggestion ?? 0) !== n(b.order)}><Money value={b.suggestion ?? 0} cents={false} /></td>{/if}
                    <td class="barcol">
                      <div class="bar" title="{formatNumber(expectedOf(b), 0)} € von {formatNumber(b.order, 0)} €">
                        <i class="used" class:over={bar.over} style:width="{bar.used}%"></i>
                        <i class="exp" class:over={bar.over} style:width="{bar.expected}%"></i>
                        <b style:left="{bar.order}%"></b>
                      </div>
                    </td>
                  </tr>
                  {#each b.hints as h (h)}<tr class="hint"><td colspan="6" class="small">{h}</td></tr>{/each}
                {/each}
              </tbody>
            </table>
          </div>
        {:else}
          <p class="muted small">Noch keine Konten mit Kapitalerträgen und keine Aufträge.</p>
        {/if}

        {#if editUnit !== u.key}
          <div class="row">
            <button class="btn" onclick={() => startEdit(u)}>Aufträge bearbeiten</button>
            {#if showExpected && u.banks.some((b) => n(b.suggestion ?? 0) !== n(b.order))}
              <button class="btn" onclick={() => applySuggestion(u)}>Vorschlag übernehmen …</button>
            {/if}
          </div>
        {/if}
      </section>

      {#if !future}
        <section class="card stack">
          <h2>
            Kapitalerträge {data.year}{#if data.units.length > 1}{' · '}{u.label}{/if}
            <Info label="Erklärung">
              Steuerpflichtige Beträge nach Teilfreistellung. Vorabpauschale: die im Januar {data.year} für {data.year - 1} angesetzte. Verlusttopf: Stand am Jahresende bei
              der Bank. Steuer geschätzt mit {formatNumber(n(u.rate) * 100, 2)} % (Abgeltungsteuer, Soli{n(u.rate) > 0.264 ? ', Kirchensteuer' : ''}); „einbehalten“ aus den
              Steuerbuchungen der Konten.
            </Info>
          </h2>
          {#if u.banks.length || n(u.foreign.net)}
            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Bank</th>
                    <th class="r">Zinsen</th>
                    <th class="r">Dividenden</th>
                    <th class="r">Aktien</th>
                    <th class="r">Sonstige</th>
                    <th class="r">Vorab&shy;pauschale</th>
                    <th class="r">Verlust&shy;topf</th>
                    <th class="r">steuer&shy;pflichtig</th>
                    <th class="r">Steuer geschätzt</th>
                    <th class="r">einbehalten</th>
                  </tr>
                </thead>
                <tbody>
                  {#each u.banks as b (b.institution)}
                    <tr>
                      <td>{b.institution}</td>
                      <td class="r">{@render amt(b.income.interest)}</td>
                      <td class="r">{@render amt(b.income.dividends)}</td>
                      <td class="r">{@render amt(n(b.income.stock_gains) - n(b.income.stock_losses), true)}</td>
                      <td class="r">{@render amt(n(b.income.other_gains) - n(b.income.other_losses), true)}</td>
                      <td class="r">{@render amt(b.income.vap)}</td>
                      <td class="r">
                        {#if n(b.pots_out.stock) || n(b.pots_out.other)}
                          <Money value={-(n(b.pots_out.stock) + n(b.pots_out.other))} />
                          {#if n(b.pots_out.stock)}<span class="muted small block">Aktien <Money value={b.pots_out.stock} /></span>{/if}
                        {:else}–{/if}
                      </td>
                      <td class="r">{@render amt(b.taxable)}</td>
                      <td class="r">{@render amt(b.tax_estimate)}</td>
                      <td class="r">{@render amt(b.withheld)}</td>
                    </tr>
                  {/each}
                  {#if sumIncome(u.foreign.income) || n(u.foreign.income.withheld)}
                    <tr>
                      <td>Ohne deutschen Steuerabzug<span class="muted small block">{u.foreign.accounts.map((a) => a.name).join(', ')}</span></td>
                      <td class="r">{@render amt(u.foreign.income.interest)}</td>
                      <td class="r">{@render amt(u.foreign.income.dividends)}</td>
                      <td class="r">{@render amt(n(u.foreign.income.stock_gains) - n(u.foreign.income.stock_losses), true)}</td>
                      <td class="r">{@render amt(n(u.foreign.income.other_gains) - n(u.foreign.income.other_losses), true)}</td>
                      <td class="r">{@render amt(u.foreign.income.vap)}</td>
                      <td class="r">–</td>
                      <td class="r">{@render amt(n(u.foreign.net) - n(u.foreign.allowance_used))}</td>
                      <td class="r">{@render amt(u.foreign.tax_due)}</td>
                      <td class="r"><Money value={u.foreign.income.withheld} /><span class="muted small block">Quellensteuer</span></td>
                    </tr>
                  {/if}
                </tbody>
              </table>
            </div>
          {:else}
            <p class="muted small">Keine Kapitalerträge in {data.year}.</p>
          {/if}
        </section>

        <section class="card stack">
          <div class="row head">
            <h2>Für die Steuererklärung{#if data.units.length > 1}{' · '}{u.label}{/if}</h2>
            <a class="btn" href="/api/tax/export.csv?year={data.year}" download data-sveltekit-reload>CSV für die Anlage KAP</a>
          </div>
          <dl>
            <dt>Pauschbetrag nicht genutzt</dt>
            <dd><Money value={u.unused} /></dd>
            {#if n(u.refund_estimate)}<dt>Erstattung über die Anlage KAP (geschätzt)</dt><dd><Money value={u.refund_estimate} /></dd>{/if}
            {#if n(u.foreign.net)}
              <dt>Erträge ohne Steuerabzug</dt><dd><Money value={u.foreign.net} /></dd>
              <dt>davon durch Pauschbetrag gedeckt</dt><dd><Money value={u.foreign.allowance_used} /></dd>
              <dt>anrechenbare Quellensteuer (max. 15 %)</dt><dd><Money value={u.foreign.creditable} /></dd>
              <dt>Steuer darauf (geschätzt)</dt><dd><Money value={u.foreign.tax_due} /></dd>
            {/if}
            {#if n(u.private_sales)}
              <dt>Private Veräußerungsgewinne (§ 23, Krypto/Edelmetall)</dt><dd><Money value={u.private_sales} /></dd>
            {/if}
          </dl>
          {#if u.hints.length}
            <ul class="hints">{#each u.hints as h (h)}<li>{h}</li>{/each}</ul>
          {:else}
            <p class="muted small">Keine Besonderheiten: die Banken haben alles abgegolten.</p>
          {/if}
        </section>
      {/if}
    {/each}

    {#if data.harvest.length}
      <section class="card stack">
        <h2>
          Gewinne steuerfrei mitnehmen
          <Info label="Erklärung">
            Was vom Freistellungsauftrag (und einem Verlusttopf) bis Jahresende voraussichtlich übrig bleibt, verfällt. Wer Gewinne in dieser Höhe realisiert und direkt wieder
            kauft, erhöht seine Einstandskurse steuerfrei. Verkauft wird nach FIFO (älteste Käufe zuerst); Teilfreistellung und bereits versteuerte Vorabpauschalen sind
            berücksichtigt, Kosten für Verkauf und Wiederkauf nicht.
          </Info>
        </h2>
        {#each data.harvest as h (h.unit + h.institution)}
          <div class="stack tight">
            <span><strong>{h.institution}</strong>{#if data.units.length > 1}{' · '}{h.unit}{/if}: noch <Money value={h.free} /> steuerfrei{#if n(h.tax_saved)}{' '}– spart bis zu <Money value={h.tax_saved} /> Steuer{/if}</span>
            <div class="table-wrap">
              <table>
                <thead><tr><th>Wertpapier</th><th class="r">verkaufen</th><th class="r">Erlös</th><th class="r">steuerpfl. Gewinn</th></tr></thead>
                <tbody>
                  {#each h.positions as p (p.account_id + ':' + p.instrument_id)}
                    <tr>
                      <td><a href="/wertpapiere/{p.instrument_id}">{p.instrument}</a><span class="muted small block">{p.account}</span></td>
                      <td class="r">{p.all ? 'alle ' : ''}{formatNumber(p.quantity, 3)} von {formatNumber(p.held, 3)}</td>
                      <td class="r"><Money value={p.proceeds} /></td>
                      <td class="r"><Money value={p.taxable_gain} /></td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
            <span class="muted small">Jede Zeile für sich: so viel dieser Position reicht allein, um den Rest auszuschöpfen.</span>
          </div>
        {/each}
      </section>
    {/if}

    {#if data.vap.rows.length || data.funds.length}
      <section class="card stack">
        <h2>
          Vorabpauschale {data.year}
          <Info label="So wird gerechnet">
            Für thesaurierende und gering ausschüttende Fonds: Wert am Jahresanfang × Basiszins ({data.vap.base_rate !== null ? `${formatNumber(data.vap.base_rate, 2)} %` : 'noch nicht hinterlegt'}) × 0,7,
            höchstens der Wertzuwachs im Jahr plus Ausschüttungen, abzüglich der Ausschüttungen; für Käufe im Jahr je vollem Monat davor 1/12 weniger. Davon ist die Teilfreistellung
            steuerfrei. Sie gilt am ersten Werktag des Folgejahres als zugeflossen ({formatDate(data.vap.charged_on)}) und mindert später den Veräußerungsgewinn.
          </Info>
        </h2>
        {#if data.vap.rows.length}
          <span class="muted small">
            {data.vap.rows.some((r) => r.estimate) ? 'Schätzung mit dem aktuellen Kurs · ' : ''}fällig Anfang {data.year + 1}: steuerpflichtig <Money value={data.vap.taxable} />
          </span>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>Fonds</th><th class="r">Stück</th><th class="r">Kurs 1.1.</th><th class="r">Kurs {data.vap.rows[0]?.estimate ? 'heute' : '31.12.'}</th><th class="r">je Stück</th><th class="r">Vorabpauschale</th><th class="r">steuerpflichtig</th><th class="r">Steuer max.</th></tr>
              </thead>
              <tbody>
                {#each data.vap.rows as r (r.account_id + ':' + r.instrument_id)}
                  <tr>
                    <td><a href="/wertpapiere/{r.instrument_id}">{r.instrument}</a><span class="muted small block">{r.account} · {pct(n(r.exemption))} frei</span></td>
                    <td class="r">{formatNumber(r.quantity, 3)}</td>
                    <td class="r"><Money value={r.price_start} /></td>
                    <td class="r"><Money value={r.price_end} /></td>
                    <td class="r"><Money value={r.vap_per_unit} /></td>
                    <td class="r"><Money value={r.vap} /></td>
                    <td class="r"><Money value={r.taxable} /></td>
                    <td class="r"><Money value={r.tax_estimate} /></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <span class="muted small">„Steuer max.“ fällt nur an, soweit der Freistellungsauftrag bei der Bank aufgebraucht ist. Halte so viel auf dem Verrechnungskonto bereit.</span>
        {:else}
          <p class="muted small">Keine Vorabpauschale für {data.year}{data.vap.base_rate !== null && n(data.vap.base_rate) <= 0 ? ' (Basiszins negativ)' : ''}.</p>
        {/if}

        {#if data.funds.length}
          <h3>Fondsart für die Teilfreistellung</h3>
          <ul class="list">
            {#each data.funds as f (f.instrument_id)}
              <li>
                <span class="name"><a href="/wertpapiere/{f.instrument_id}">{f.name}</a>{#if f.isin}<span class="muted small">{f.isin}</span>{/if}</span>
                <label class="inline">
                  <select value={f.guessed ? '' : f.fund_type} onchange={(e) => setFundType(f.instrument_id, (e.currentTarget as HTMLSelectElement).value)} aria-label="Fondsart {f.name}">
                    <option value="">geschätzt: {data.fund_types[f.fund_type]}</option>
                    {#each Object.entries(data.fund_types) as [key, label] (key)}<option value={key}>{label}</option>{/each}
                  </select>
                </label>
              </li>
            {/each}
          </ul>
        {/if}
      </section>
    {/if}
  {:else if !error}
    <p class="muted">Lädt …</p>
  {/if}
</div>

<style>
  h1,
  h2 {
    margin: 0;
  }
  h3 {
    font-size: 1rem;
    margin: 8px 0 0;
  }
  .head {
    justify-content: space-between;
  }
  .small {
    font-size: 0.8rem;
  }
  p.small {
    margin: 0;
  }
  .block {
    display: block;
  }
  .tight {
    gap: 8px;
  }
  .inline {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .inline select {
    width: auto;
  }
  .grow {
    flex: 1;
  }
  .settings {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(260px, 100%), 1fr));
    gap: 16px;
  }
  fieldset {
    border: 1px solid var(--border);
    border-radius: 10px;
    display: grid;
    gap: 8px;
    margin: 0;
    padding: 8px 12px 12px;
  }
  legend {
    color: var(--muted);
    font-size: 0.9rem;
  }
  .check {
    display: flex;
    gap: 8px;
    align-items: center;
    color: var(--text);
  }
  .check input {
    width: auto;
    min-height: 0;
  }
  .edit {
    flex-wrap: nowrap;
  }
  .edit > :global(*:first-child) {
    flex: 2;
  }
  .edit > :global(*:nth-child(2)) {
    flex: 1;
  }
  .table-wrap {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
  }
  th {
    font-weight: 500;
    color: var(--muted);
    font-size: 0.8rem;
    text-align: left;
    padding: 0 8px 4px 0;
  }
  td {
    padding: 6px 8px 6px 0;
    border-top: 1px solid var(--border);
    font-variant-numeric: tabular-nums;
    vertical-align: top;
  }
  .r {
    text-align: right;
    white-space: nowrap;
  }
  td:first-child {
    min-width: 9rem;
  }
  tr.hint td {
    border-top: 0;
    padding-top: 0;
    color: var(--warn);
  }
  td.changed {
    font-weight: 600;
  }
  .barcol {
    width: 30%;
    min-width: 100px;
  }
  .bar {
    position: relative;
    display: flex;
    height: 10px;
    margin-top: 6px;
    border-radius: 5px;
    background: var(--surface-2);
  }
  .bar i {
    display: block;
    height: 100%;
  }
  .bar i:first-child {
    border-radius: 5px 0 0 5px;
  }
  .used {
    background: var(--accent);
  }
  .exp {
    background: var(--accent-soft);
    border: 1px dashed var(--accent);
    box-sizing: border-box;
  }
  .used.over {
    background: var(--warn);
  }
  .exp.over {
    border-color: var(--warn);
    background: #fef3c7;
  }
  .bar b {
    position: absolute;
    top: -3px;
    bottom: -3px;
    width: 2px;
    margin-left: -1px;
    background: var(--text);
  }
  .sr {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
  }
  dl {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 4px 12px;
    margin: 0;
    font-size: 0.9rem;
  }
  dt {
    color: var(--muted);
  }
  dd {
    margin: 0;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .hints {
    margin: 0;
    padding-left: 1.2rem;
    display: grid;
    gap: 6px;
    font-size: 0.9rem;
  }
  .list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .list li {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: 6px 0;
    border-top: 1px solid var(--border);
    flex-wrap: wrap;
  }
  .name {
    display: grid;
    min-width: 0;
  }
  a {
    color: inherit;
  }
  a.btn {
    color: var(--text);
  }
</style>
