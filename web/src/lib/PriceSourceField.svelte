<script lang="ts">
  // Price source of an instrument: automatic (order from the settings), one fixed source, or by hand.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import { sourceLabel } from './priceSources.ts';
  import SymbolSearch from './SymbolSearch.svelte';

  interface Result {
    symbol: string;
    name: string;
    exchange: string;
    type: string;
  }

  let {
    source = $bindable(),
    symbol = $bindable(),
    details = $bindable(),
    query = '',
    onpick = () => {}
  }: {
    source: string;
    symbol: string | null;
    details: Record<string, any>;
    query?: string;
    onpick?: (r: Result, source: string) => void;
  } = $props();

  let available = $state<string[]>(['onvista', 'yahoo']);
  onMount(async () => {
    try {
      available = (await api.get<{ key: string }[]>('/api/prices/sources')).map((s) => s.key);
    } catch {
      // keep the defaults
    }
  });

  const FIXED = ['onvista', 'yahoo', 'eodhd', 'onvista_quote'];
  // the symbol of a fixed source is searched at that source (the quote uses onvista's)
  const searchSource = $derived(source === 'onvista_quote' ? 'onvista' : source);
  const remembered = $derived(
    ['onvista', 'eodhd'].filter((k) => details?.[`${k}_symbol`]).map((k) => `${sourceLabel(k)}: ${details[`${k}_symbol`]}`)
  );

  function change() {
    if (!FIXED.includes(source)) symbol = null;
  }
</script>

<label>
  Kursquelle
  <select bind:value={source} onchange={change}>
    <option value="auto">Automatisch</option>
    <option value="onvista">Nur onvista</option>
    <option value="yahoo">Nur Yahoo Finance</option>
    <option value="eodhd" disabled={!available.includes('eodhd') && source !== 'eodhd'}>Nur EODHD{available.includes('eodhd') ? '' : ' (nicht eingerichtet)'}</option>
    <option value="onvista_quote">Nur onvista, aktueller Kurs</option>
    <option value="manual">Von Hand</option>
  </select>
</label>
{#if FIXED.includes(source)}
  <div class="field wide">
    <span class="field-label">{source === 'yahoo' ? 'Yahoo-Symbol' : source === 'eodhd' ? 'EODHD-Symbol' : 'onvista-Wertpapier'} <span class="muted">(leer: per ISIN suchen)</span></span>
    <SymbolSearch source={searchSource} bind:symbol {query} onpick={(r) => onpick(r, searchSource)} />
  </div>
{:else if source === 'auto'}
  <div class="field wide">
    <span class="field-label">Yahoo-Symbol <span class="muted">(optional – Reihenfolge der Quellen unter Einstellungen; onvista und EODHD finden das Wertpapier per ISIN)</span></span>
    <SymbolSearch source="yahoo" bind:symbol={details.yahoo_symbol} {query} onpick={(r) => onpick(r, 'yahoo')} />
    {#if remembered.length}<span class="muted small">Gemerkt: {remembered.join(' · ')}</span>{/if}
  </div>
{/if}

<style>
  .field {
    display: grid;
    gap: 4px;
  }
  .wide {
    grid-column: 1 / -1;
  }
  .field-label {
    font-size: 0.9rem;
    color: var(--muted);
  }
  .small {
    font-size: 0.8rem;
  }
</style>
