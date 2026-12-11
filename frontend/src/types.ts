// Mirrors the fixed POST /api/plan contract. Field names must not change.

export type Risk = 0 | 1 | 2 | 3 | 4 | null;
export type LonLat = [number, number];

export interface PlanRequest {
  origin: string;
  destination: string;
  depart_at: string;
  load_lb: number;
  interval_mi: number;
}

export interface Place {
  label: string;
  lat: number;
  lon: number;
}

export interface Checkpoint {
  mile: number;
  lat: number;
  lon: number;
  eta: string;
  wind_mph: number | null;
  rain_in_hr: number | null;
  snow_in_hr: number | null;
  risk: Risk;
  cause: 'wind' | 'rain' | 'snow' | null;
}

export interface Segment {
  from_mile: number;
  to_mile: number;
  risk: Risk;
  coords: LonLat[];
}

export interface Route {
  id: string;
  rank: number;
  geometry: LonLat[];
  distance_mi: number;
  drive_s: number;
  travel_s: number;
  checkpoints: Checkpoint[];
  segments: Segment[];
  summary: {
    miles_by_risk: number[];
    unknown_miles: number;
    avg_risk: number | null;
    travel_s: number;
  };
}

export interface Plan {
  depart_at: string;
  load_lb: number;
  interval_mi: number;
  origin: Place;
  destination: Place;
  recommended_id: string | null;
  warnings: string[];
  routes: Route[];
  heatmap: {
    hours: string[];
    step_deg: number;
    cells: { lat: number; lon: number; risk: Risk[] }[];
  };
}
