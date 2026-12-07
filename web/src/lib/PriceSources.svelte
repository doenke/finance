<script lang="ts">
  // Einstellungen → Kurse: order of the price sources and the last attempt per instrument and source.
  import { api } from '#lib/api.ts';
  import { formatDate } from '#lib/format.ts';
  import { columns, shortDate, sourceLabel, STATUS_LABELS, when, type Chain, type Fetch, type Step } from '#lib/priceSources.ts';

  interface Row {
    id: number;
    name: string;
    price_source: string;
    last_date: string | null;
    last_source: string | null;
    fetches: Record<string, Fetch>;
  }

  let { reload = 0 }: { reload?: number } = $props();

  let chain = $state<Chain | null>(null);
  let rows = $state<Row[]>([]);
  let steps = $state<Step[]>([]);
  let dirty = $state(false);
  let error = $state('');
  let info = $state('');
  interface Usage {
    daily_limit?: number | null;
    used?: number;
    remaining?: number | null;
    extra?: number;
    error?: string;
  }
  let limits = $state<{ eodhd: Usage | null } | null>(null);

  async function load() {
    try {
      const res = await api.get<Chain & { instruments: Row[] }>('/api/prices/overview');
      chain = res;
      rows = res.instruments;
      steps = res.steps.map((s) => ({ ...s }));
      dirty = false;
    } catch (e) {
      error = (e as Error).message;
    }
    // quota is shown when the source tells it; a failure here must not hide the rest
    limits = await api.get<{ eodhd: Usage | null }>('/api/prices/limits').catch(() => null);
  }

  const n = (v: number | null | undefined) => (v ?? 0).toLocaleString('de-DE');

  $effect(() => {
    void reload;
    load();
  });

  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= steps.length) return;
    [steps[i], steps[j]] = [steps[j], steps[i]];
    dirty = true;
  }

  async function save() {
    error = '';
    info = '';
    try {
      await api.put('/api/prices/chain', { order: steps.filter((s) => s.enabled).map((s) => s.key) });
      info = 'Reihenfolge gespeichert. Sie gilt ab dem nächsten Abruf.';
      await load();
    } catch (e) {
      error = (e as Error).message;
    }
  }

  const cols = $derived(chain ? columns(chain) : []);
  const problems = $derived(
    rows.flatMap((r) =>
      Object.values(r.fetches)
        .filter((f) => ['error', 'throttled', 'paused'].includes(f.status))
        .map((f) => ({ name: r.name, f }))
    )
  );
  const ownLabel = (r: Row) => (r.price_source === 'auto' ? 'automatisch' : `nur ${sourceLabel(r.price_source)}`);
</script>

<div class="stack">
  <h3>Reihenfolge der Kursquellen</h3>
  <p class="muted small">
    Finanzen fragt die Quellen von oben nach unten und nimmt die erste, die Kurse liefert. Das gilt für alle Wertpapiere mit der Kursquelle „Automatisch“; ist am Wertpapier eine Quelle fest gewählt, fragt Finanzen nur diese.
    Meldet eine Quelle „zu viele Anfragen“, macht sie eine Stunde Pause.
  </p>
  <ol class="steps">
    {#each steps as s, i (s.key)}
      <li class:off={!s.enabled}>
        <label class="check">
          <input type="checkbox" bind:checked={s.enabled} onchange={() => (dirty = true)} disabled={s.key === 'eodhd' && !chain?.eodhd} />
          <span>
            <strong>{s.label}</strong>
            <span class="muted small block">
              {s.hint}{#if s.key === 'eodhd' && !chain?.eodhd}{' '}– nicht eingerichtet{/if}{#if chain?.paused[s.key]}{' '}– Pause bis {when(chain.paused[s.key])}{/if}
            </span>
            {#if s.key === 'eodhd' && limits?.eodhd}
              {@const u = limits.eodhd}
              {#if u.error}
                <span class="small block neg">Kontingent nicht abrufbar: {u.error}</span>
              {:else}
                <span class="small block quota">
                  Heute noch <strong class:neg={u.remaining === 0}>{n(u.remaining)}</strong> von {n(u.daily_limit)} Abrufen
                  · <strong>{n(u.extra)}</strong> Zusatzabrufe
                </span>
              {/if}
            {/if}
          </span>
        </label>
        <span class="arrows">
          <button type="button" class="btn icon" onclick={() => move(i, -1)} disabled={i === 0} aria-label="{s.label} nach oben">↑</button>
          <button type="button" class="btn icon" onclick={() => move(i, 1)} disabled={i === steps.length - 1} aria-label="{s.label} nach unten">↓</button>
        </span>
      </li>
    {/each}
  </ol>
  {#if dirty}
    <div class="row">
      <button type="button" class="btn primary" onclick={save}>Reihenfolge speichern</button>
      <button type="button" class="btn" onclick={load}>Verwerfen</button>
    </div>
  {/if}
  {#if info}<p class="small">{info}</p>{/if}
  {#if error}<p class="error small">{error}</p>{/if}

  <h3>Woher die Kurse kommen</h3>
  {#if rows.length}
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Wertpapier</th>
            <th>Letzter Kurs</th>
            {#each cols as c (c)}<th class:off={!chain?.order.includes(c)}>{sourceLabel(c)}</th>{/each}
          </tr>
        </thead>
        <tbody>
          {#each rows as r (r.id)}
            <tr>
              <td><a href="/wertpapiere/{r.id}">{r.name}</a><span class="muted small block">{ownLabel(r)}</span></td>
              <td class="nowrap">
                {#if r.last_date}{formatDate(r.last_date)}<span class="muted small block">{sourceLabel(r.last_source)}</span>{:else}–{/if}
              </td>
              {#each cols as c (c)}
                {@const f = r.fetches[c]}
                <td class="cell {f?.status ?? 'none'}" title={f ? `${STATUS_LABELS[f.status]}${f.message ? ': ' + f.message : ''} (${when(f.attempted_at)})` : 'noch nicht gefragt'}>
                  {#if f}
                    <span class="badge">{f.status === 'ok' ? '✓' : f.status === 'empty' ? '✓' : f.status === 'no_symbol' ? '–' : f.status === 'error' ? '✗' : '⏸'}</span>
                    {f.status === 'ok' ? `bis ${shortDate(f.latest_date)}` : STATUS_LABELS[f.status]}
                    <span class="muted small block">{when(f.attempted_at)}</span>
                  {:else}
                    <span class="muted">–</span>
                  {/if}
                </td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    {#if problems.length}
      <h3>Meldungen der Quellen</h3>
      <ul class="problems small">
        {#each problems as p (p.name + p.f.source)}
          <li><strong>{p.name} · {sourceLabel(p.f.source)}</strong> ({when(p.f.attempted_at)}): {p.f.message}</li>
        {/each}
      </ul>
    {/if}
  {:else}
    <p class="muted small">Noch keine Wertpapiere mit automatischen Kursen.</p>
  {/if}
</div>

<style>
  h3 {
    margin: 0;
    font-size: 1rem;
  }
  .small {
    font-size: 0.8rem;
  }
  p.small {
    margin: 0;
  }
  .quota {
    margin-top: 2px;
  }
  .neg {
    color: var(--neg);
  }
  .block {
    display: block;
  }
  .steps {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 6px;
  }
  .steps li {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 10px;
  }
  .steps li.off {
    opacity: 0.55;
  }
  .steps .check {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 10px;
    align-items: start;
    flex: 1;
  }
  .steps .check input {
    width: 18px;
    height: 18px;
    min-height: 0;
    margin: 2px 0 0;
    padding: 0;
  }
  .arrows {
    display: flex;
    gap: 4px;
  }
  .btn.icon {
    padding: 0;
    width: 36px;
    min-height: 36px;
  }
  .table-wrap {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
  }
  th,
  td {
    text-align: left;
    padding: 6px 8px;
    border-top: 1px solid var(--border);
    vertical-align: top;
  }
  th.off {
    opacity: 0.55;
  }
  .nowrap,
  .cell {
    white-space: nowrap;
  }
  .badge {
    font-weight: 700;
  }
  .cell.ok .badge,
  .cell.empty .badge {
    color: var(--pos);
  }
  .cell.error .badge {
    color: var(--neg);
  }
  .cell.throttled .badge,
  .cell.paused .badge {
    color: var(--warn, var(--muted));
  }
  .problems {
    margin: 0;
    padding-left: 18px;
    display: grid;
    gap: 4px;
  }
  a {
    color: inherit;
  }
</style>
