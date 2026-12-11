import { useEffect, useRef, useState } from 'react';
import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  Popup,
  setWorkerUrl,
  type ExpressionSpecification,
  type GeoJSONSource,
} from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import { LEVELS, UNKNOWN, level } from './risk';
import type { Checkpoint, Plan } from './types';

// maplibre resolves its worker relative to its own file, which Vite moves when bundling.
setWorkerUrl(workerUrl);

export const localTime = (iso: string) =>
  new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

// Risk ints from `from` up get their colour; lower ints and null get `fallback`.
const riskColor = (input: ExpressionSpecification, from: number, fallback: string) =>
  ['match', input, ...LEVELS.slice(from).flatMap((l, i) => [i + from, l.color]), fallback] as ExpressionSpecification;

const collection = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({ type: 'FeatureCollection', features });

const setData = (map: MapLibreMap, id: string, features: GeoJSON.Feature[]) =>
  map.getSource<GeoJSONSource>(id)!.setData(collection(features));

const num = (v: number | null, unit: string) => (v == null ? 'n/a' : `${v} ${unit}`);

const describe = (c: Checkpoint) =>
  [
    `Mile ${c.mile.toFixed(0)}`,
    `ETA ${localTime(c.eta)}`,
    `Wind gust ${num(c.wind_mph, 'mph')}`,
    `Rain ${num(c.rain_in_hr, 'in/hr')}`,
    `Snow ${num(c.snow_in_hr, 'in/hr')}`,
    `Risk ${level(c.risk).label}${c.cause ? ` (${c.cause})` : ''}`,
  ].join('\n');

type Props = {
  plan: Plan | null;
  selected: string;
  onSelect: (id: string) => void;
  hour: number;
  showHeat: boolean;
};

export default function MapView({ plan, selected, onSelect, hour, showHeat }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  // The click handler is bound once, so it reads the selected route's checkpoints through a ref.
  const checkpoints = useRef<Checkpoint[]>([]);
  // closeOnClick would close this shared popup right after a click on the next checkpoint reopens it.
  const [popup] = useState(() => new Popup({ maxWidth: '260px', closeOnClick: false }));

  useEffect(() => {
    const m = new MapLibreMap({
      container: container.current!,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: [-98.5, 39.5],
      zoom: 3.5,
    });
    m.on('load', () => {
      for (const id of ['heat', 'routes', 'checkpoints']) m.addSource(id, { type: 'geojson', data: collection([]) });
      m.addLayer({ id: 'heat', type: 'fill', source: 'heat', paint: { 'fill-opacity': 0.35 } });
      m.addLayer({
        id: 'routes',
        type: 'line',
        source: 'routes',
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': riskColor(['get', 'risk'], 0, UNKNOWN.color) },
      });
      m.addLayer({
        id: 'checkpoints',
        type: 'circle',
        source: 'checkpoints',
        paint: {
          'circle-radius': 6,
          'circle-color': riskColor(['get', 'risk'], 0, UNKNOWN.color),
          'circle-stroke-width': 2,
          'circle-stroke-color': '#fff',
        },
      });
      m.on('click', (e) => {
        // Topmost first, so a checkpoint wins over the route line under it.
        const f = m.queryRenderedFeatures(e.point, { layers: ['checkpoints', 'routes'] })[0];
        if (f?.layer.id === 'checkpoints') {
          const c = checkpoints.current[f.properties.i];
          popup.setLngLat([c.lon, c.lat]).setText(describe(c)).addTo(m);
          return;
        }
        popup.remove();
        if (f) onSelect(f.properties.route);
      });
      for (const id of ['routes', 'checkpoints']) {
        m.on('mouseenter', id, () => (m.getCanvas().style.cursor = 'pointer'));
        m.on('mouseleave', id, () => (m.getCanvas().style.cursor = ''));
      }
      setMap(m);
    });
    return () => m.remove();
  }, []);

  useEffect(() => {
    if (!map) return;
    const routes = plan?.routes ?? [];
    setData(
      map,
      'routes',
      routes.flatMap((r) =>
        r.segments.map((s) => ({
          type: 'Feature' as const,
          properties: { route: r.id, risk: s.risk },
          geometry: { type: 'LineString' as const, coordinates: s.coords },
        })),
      ),
    );
    const half = (plan?.heatmap.step_deg ?? 0) / 2;
    setData(
      map,
      'heat',
      (plan?.heatmap.cells ?? []).map(({ lat, lon, risk }) => ({
        type: 'Feature' as const,
        properties: Object.fromEntries(risk.map((r, i) => [`h${i}`, r])),
        geometry: {
          type: 'Polygon' as const,
          coordinates: [[[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half], [lon - half, lat - half]]],
        },
      })),
    );
    if (!plan) return;
    const markers = [
      new Marker({ color: '#1d4ed8' })
        .setLngLat([plan.origin.lon, plan.origin.lat])
        .setPopup(new Popup().setText(`Origin: ${plan.origin.label}`)),
      new Marker({ color: '#111827' })
        .setLngLat([plan.destination.lon, plan.destination.lat])
        .setPopup(new Popup().setText(`Destination: ${plan.destination.label}`)),
    ];
    markers.forEach((mk) => mk.addTo(map));
    const bounds = new LngLatBounds();
    routes.forEach((r) => r.geometry.forEach((p) => bounds.extend(p)));
    map.fitBounds(bounds, { padding: 60 });
    return () => markers.forEach((mk) => mk.remove());
  }, [map, plan]);

  useEffect(() => {
    if (!map) return;
    const isSelected: ExpressionSpecification = ['==', ['get', 'route'], selected];
    map.setPaintProperty('routes', 'line-width', ['case', isSelected, 7, 3]);
    map.setPaintProperty('routes', 'line-opacity', ['case', isSelected, 1, 0.4]);
    map.setLayoutProperty('routes', 'line-sort-key', ['case', isSelected, 1, 0]);
    checkpoints.current = plan?.routes.find((r) => r.id === selected)?.checkpoints ?? [];
    setData(
      map,
      'checkpoints',
      checkpoints.current.map((c, i) => ({
        type: 'Feature' as const,
        properties: { i, risk: c.risk },
        geometry: { type: 'Point' as const, coordinates: [c.lon, c.lat] },
      })),
    );
    popup.remove();
  }, [map, plan, selected, popup]);

  useEffect(() => {
    // Only the paint expression changes with the hour; the heat source keeps its data.
    map?.setPaintProperty('heat', 'fill-color', riskColor(['get', `h${hour}`], 1, 'rgba(0,0,0,0)'));
  }, [map, hour]);

  useEffect(() => {
    map?.setLayoutProperty('heat', 'visibility', showHeat ? 'visible' : 'none');
  }, [map, showHeat]);

  return <div ref={container} className="map-canvas" />;
}
