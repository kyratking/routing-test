import { useState, type FormEvent } from 'react';
import MapView, { localTime } from './MapView';
import { LEVELS, UNKNOWN, level } from './risk';
import type { Plan, PlanRequest, Risk, Route } from './types';

const pad = (n: number) => String(n).padStart(2, '0');
const HERE_KEY = 'hereApiKey';

// datetime-local takes local wall time, so shift by the offset before toISOString.
function defaultDepart() {
  const d = new Date(Date.now() + 3600e3);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60e3).toISOString().slice(0, 16);
}

// "2026-12-10T08:00" -> "2026-12-10T08:00:00-07:00", using the offset in force on that date.
function withOffset(local: string) {
  const off = -new Date(local).getTimezoneOffset();
  const abs = Math.abs(off);
  return `${local}:00${off < 0 ? '-' : '+'}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

function duration(s: number) {
  const min = Math.round(s / 60);
  return `${Math.floor(min / 60)} h ${pad(min % 60)} min`;
}

const swatch = (color: string) => <i className="swatch" style={{ background: color }} />;

function RouteCard({ route, recommended, selected, onSelect }: {
  route: Route;
  recommended: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const { summary } = route;
  const avg = summary.avg_risk == null ? UNKNOWN : level(Math.round(summary.avg_risk) as Risk);
  const miles = [...LEVELS.map((l, i) => ({ ...l, mi: summary.miles_by_risk[i] })), { ...UNKNOWN, mi: summary.unknown_miles }]
    .filter((x) => x.mi > 0);
  return (
    <button type="button" className="card" aria-pressed={selected} onClick={onSelect}>
      <span className="card-head">
        <strong>Route {route.rank}</strong>
        {recommended && <span className="badge">Recommended</span>}
      </span>
      <span>
        {route.distance_mi.toFixed(0)} mi · {duration(route.travel_s)} total ({duration(route.drive_s)} driving)
      </span>
      <span>
        Average risk: {swatch(avg.color)}
        {summary.avg_risk == null ? avg.label : `${summary.avg_risk.toFixed(1)} ${avg.label}`}
      </span>
      <span className="bar" aria-hidden="true">
        {miles.map((x) => <span key={x.label} style={{ flexGrow: x.mi, background: x.color }} />)}
      </span>
      <span className="miles">
        {miles.map((x) => (
          <span key={x.label}>
            {swatch(x.color)}
            {x.label} {x.mi.toFixed(0)} mi
          </span>
        ))}
      </span>
    </button>
  );
}

export default function App() {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [hour, setHour] = useState(0);
  const [showHeat, setShowHeat] = useState(true);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const request: PlanRequest = {
      origin: String(form.get('origin')),
      destination: String(form.get('destination')),
      depart_at: withOffset(String(form.get('depart'))),
      load_lb: Number(form.get('load')),
      interval_mi: Number(form.get('interval')),
    };
    const hereKey = String(form.get('hereKey')).trim();
    if (hereKey) localStorage.setItem(HERE_KEY, hereKey);
    else localStorage.removeItem(HERE_KEY);
    setLoading(true);
    setError('');
    try {
      const res = await fetch('/api/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(hereKey ? { 'X-Here-Api-Key': hereKey } : {}) },
        body: JSON.stringify(request),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok || !body) throw new Error(body?.error ?? `Request failed (HTTP ${res.status})`);
      setPlan(body);
      setSelected(body.recommended_id ?? body.routes[0].id);
      setHour(0);
    } catch (err) {
      setPlan(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  const routes = plan ? [...plan.routes].sort((a, b) => a.rank - b.rank) : [];

  return (
    <>
      <aside className="panel">
        <h1>Truck Weather Router</h1>
        <form onSubmit={submit} aria-busy={loading}>
          <label>
            Origin
            <input name="origin" required placeholder="Denver, CO" />
          </label>
          <label>
            Destination
            <input name="destination" required placeholder="Kansas City, MO" />
          </label>
          <label>
            Departure
            <input name="depart" type="datetime-local" required defaultValue={defaultDepart()} />
          </label>
          <label>
            Load weight (lb)
            <input name="load" type="number" min="1" step="1" required defaultValue="42000" />
          </label>
          <label>
            Checkpoint interval
            <select name="interval" defaultValue="25">
              <option value="10">Every 10 mi</option>
              <option value="25">Every 25 mi</option>
              <option value="50">Every 50 mi</option>
            </select>
          </label>
          <label>
            HERE API key (optional)
            <input
              name="hereKey"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="Free truck routing without one"
              defaultValue={localStorage.getItem(HERE_KEY) ?? ''}
            />
          </label>
          <button type="submit" disabled={loading}>
            {loading ? 'Planning routes…' : 'Plan routes'}
          </button>
        </form>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        {!!plan?.warnings.length && (
          <ul className="warnings">
            {plan.warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
        )}

        {routes.map((r) => (
          <RouteCard
            key={r.id}
            route={r}
            recommended={r.id === plan?.recommended_id}
            selected={r.id === selected}
            onSelect={() => setSelected(r.id)}
          />
        ))}
      </aside>

      <main className="map">
        <MapView plan={plan} selected={selected} onSelect={setSelected} hour={hour} showHeat={showHeat} />
        <div className="overlay">
          <ul className="legend" aria-label="Risk legend">
            {[...LEVELS, UNKNOWN].map((l) => (
              <li key={l.label}>
                {swatch(l.color)}
                {l.label}
              </li>
            ))}
          </ul>
          {plan && (
            <>
              <label className="inline">
                <input type="checkbox" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} />
                Corridor risk heatmap
              </label>
              <label>
                Forecast hour
                <input
                  type="range"
                  min={0}
                  max={plan.heatmap.hours.length - 1}
                  value={hour}
                  disabled={!showHeat}
                  onChange={(e) => setHour(Number(e.target.value))}
                />
              </label>
              <output>
                +{hour} h · {localTime(plan.heatmap.hours[hour])}
              </output>
            </>
          )}
        </div>
      </main>
    </>
  );
}
