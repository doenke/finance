// Price sources and the protocol of the last attempts (Einstellungen → Kurse, Wertpapier-Seite).

export interface Fetch {
  source: string;
  symbol: string;
  status: 'ok' | 'empty' | 'error' | 'throttled' | 'paused' | 'no_symbol';
  message: string;
  count: number;
  latest_date: string | null;
  attempted_at: string;
  last_ok_at: string | null;
}

export interface Step {
  key: string;
  label: string;
  hint: string;
  enabled: boolean;
}

export interface Chain {
  order: string[];
  steps: Step[];
  eodhd: boolean;
  paused: Record<string, string>;
}

export const SOURCE_LABELS: Record<string, string> = {
  onvista: 'onvista',
  yahoo: 'Yahoo',
  eodhd: 'EODHD',
  onvista_quote: 'onvista, aktueller Kurs',
  manual: 'von Hand',
  auto: 'automatisch'
};

export const sourceLabel = (s: string | null | undefined) => (s ? (SOURCE_LABELS[s] ?? s) : '–');

export const STATUS_LABELS: Record<Fetch['status'], string> = {
  ok: 'Kurse geladen',
  empty: 'nichts Neues',
  error: 'Fehler',
  throttled: 'zu viele Anfragen',
  paused: 'Pause',
  no_symbol: 'kein Symbol'
};

// All sources as columns: the active ones in their order, then the switched-off ones.
export function columns(chain: Chain): string[] {
  return [...chain.order, ...['onvista', 'yahoo', 'eodhd', 'onvista_quote'].filter((k) => !chain.order.includes(k))];
}

export function when(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  return `${d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' })} ${d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })}`;
}

export const shortDate = (iso: string | null | undefined) => (iso ? new Date(iso + 'T12:00:00').toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' }) : '');
