<script lang="ts">
  // Import of the Digitale Rentenübersicht (CSV export from rentenuebersicht.de).
  import { api, type Account } from '#lib/api.ts';
  import { formatDate } from '#lib/format.ts';
  import Money from '#lib/Money.svelte';
  import { household } from '#lib/persons.svelte.ts';
  import { session } from '#lib/session.svelte.ts';

  interface Row {
    line: number;
    institution: string;
    contract_no: string;
    product_type: string;
    product_name: string;
    product_label: string;
    date: string | null;
    payout_start: string | null;
    projected: string | null;
    current: string | null;
    capital: string | null;
    note: string;
    error: string;
    account_id: number | null;
    name: string;
    newer_exists?: boolean;
  }

  let { ondone }: { ondone?: () => void } = $props();

  let open = $state(false);
  let personId = $state<number | null>(session.me?.person_id ?? null);
  let text = $state('');
  let filename = $state('');
  let rows = $state<Row[]>([]);
  // per line: account id as string, "new" or "skip"
  let target = $state<Record<number, string>>({});
  let names = $state<Record<number, string>>({});
  let contracts = $state<Account[]>([]);
  let error = $state('');
  let info = $state('');
  let busy = $state(false);

  const persons = $derived(household.persons.filter((p) => !p.archived));
  const own = $derived(contracts.filter((a) => personId !== null && a.owners.some((o) => o.person_id === personId)));

  async function preview() {
    if (!text || personId === null) return;
    busy = true;
    error = '';
    info = '';
    try {
      const [res, accounts] = await Promise.all([
        api.post<{ rows: Row[] }>('/api/pensions/overview/preview', { person_id: personId, text }),
        api.get<Account[]>('/api/accounts')
      ]);
      contracts = accounts.filter((a) => a.kind === 'altersvorsorge' && !a.closed);
      rows = res.rows;
      target = Object.fromEntries(rows.map((r) => [r.line, r.error ? 'skip' : r.account_id === null ? 'new' : String(r.account_id)]));
      names = Object.fromEntries(rows.map((r) => [r.line, r.name]));
    } catch (e) {
      rows = [];
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  async function onFile(event: Event) {
    const file = (event.currentTarget as HTMLInputElement).files?.[0];
    if (!file) return;
    filename = file.name;
    text = await file.text();
    await preview();
  }

  async function commit() {
    busy = true;
    error = '';
    try {
      const choices = rows.map((r) => {
        const t = target[r.line];
        return t === 'skip' ? { line: r.line, skip: true } : t === 'new' ? { line: r.line, account_id: null, name: names[r.line] } : { line: r.line, account_id: Number(t) };
      });
      const res = await api.post<{ updated: number; created: number; skipped: number; valuations: number }>('/api/pensions/overview/commit', { person_id: personId, text, choices });
      const parts = [`${res.updated} Verträge aktualisiert`];
      if (res.created) parts.push(`${res.created} neu angelegt`);
      if (res.valuations) parts.push(`${res.valuations} Kapitalstände eingetragen`);
      if (res.skipped) parts.push(`${res.skipped} übersprungen`);
      info = parts.join(', ') + '.';
      rows = [];
      text = '';
      filename = '';
      ondone?.();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section class="card stack">
  <div class="row head">
    <h2>Digitale Rentenübersicht</h2>
    <button type="button" class="btn" onclick={() => (open = !open)} aria-expanded={open}>{open ? 'Schließen' : 'Importieren'}</button>
  </div>
  {#if info}<p class="ok small">{info}</p>{/if}
  {#if open}
    <p class="muted small">
      Melde dich bei rentenuebersicht.de an und exportiere deine Vorsorgeansprüche als CSV-Datei. Finanzen ordnet jeden Vertrag über Vertragsnummer,
      Anbieter und Produktart zu, speichert die Werte im Verlauf des Vertrags und trägt den Kapitalstand als Bewertung ein.
    </p>
    <div class="inputs">
      <label>
        Person
        <select bind:value={personId} onchange={preview}>
          {#each persons as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
        </select>
      </label>
      <label>
        Datei
        <input type="file" accept=".csv,text/csv" onchange={onFile} disabled={personId === null} />
        {#if filename}<span class="muted small">Geladen: {filename}</span>{/if}
      </label>
    </div>
    {#if error}<p class="error">{error}</p>{/if}
    {#if rows.length}
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Vertrag</th><th>Stand</th><th class="num">Rente / Monat</th><th class="num">Kapital</th><th>Übernehmen in</th></tr>
          </thead>
          <tbody>
            {#each rows as r (r.line)}
              <tr class:skip={target[r.line] === 'skip'}>
                <td>
                  <strong>{r.institution}</strong>
                  <span class="muted small block">{r.product_label}{#if r.product_name}{' · '}{r.product_name}{/if}{#if r.contract_no}{' · '}{r.contract_no}{/if}</span>
                  {#if r.payout_start}<span class="muted small block">ab {formatDate(r.payout_start)}</span>{/if}
                  {#if r.error}<span class="error small block">{r.error}</span>{/if}
                </td>
                <td>
                  {r.date ? formatDate(r.date) : '–'}
                  {#if r.newer_exists}<span class="muted small block">neuerer Stand vorhanden</span>{/if}
                </td>
                <td class="num">
                  {#if r.projected}<Money value={r.projected} />{:else}–{/if}
                  {#if r.current}<span class="muted small block">erreicht <Money value={r.current} /></span>{/if}
                </td>
                <td class="num">{#if r.capital}<Money value={r.capital} />{:else}–{/if}</td>
                <td>
                  <select bind:value={target[r.line]} disabled={!!r.error} aria-label="Ziel für {r.institution}">
                    {#each own as a (a.id)}<option value={String(a.id)}>{a.name}</option>{/each}
                    <option value="new">Neuer Vertrag</option>
                    <option value="skip">Überspringen</option>
                  </select>
                  {#if target[r.line] === 'new'}<input class="name" bind:value={names[r.line]} maxlength="120" aria-label="Name des neuen Vertrags" />{/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <div class="row">
        <button type="button" class="btn primary" onclick={commit} disabled={busy}>Übernehmen</button>
        <button type="button" class="btn" onclick={() => { rows = []; text = ''; filename = ''; }} disabled={busy}>Verwerfen</button>
      </div>
    {/if}
  {/if}
</section>

<style>
  h2 {
    margin: 0;
  }
  .head {
    justify-content: space-between;
    flex-wrap: wrap;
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
  .inputs {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
    gap: 12px 16px;
  }
  .inputs label {
    display: grid;
    gap: 4px;
    align-content: start;
  }
  .table-wrap {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
  }
  th,
  td {
    text-align: left;
    padding: 6px 8px;
    border-top: 1px solid var(--border);
    vertical-align: top;
  }
  .num {
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  tr.skip td {
    opacity: 0.5;
  }
  td select,
  td .name {
    width: 100%;
    min-width: 160px;
  }
  td .name {
    margin-top: 4px;
  }
  .ok {
    color: var(--pos);
  }
</style>
