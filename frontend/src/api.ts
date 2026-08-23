// Thin fetch wrapper over the backend API. All URLs are relative (/api/...),
// served by the vite dev proxy or nginx in production.

import type {
  AnomalyRow,
  ChatReply,
  Incident,
  Scenario,
  ServiceMapData,
  ServiceSummary,
  TimeSeries,
} from './types';

const BASE = '/api';

class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 200)}`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  incidents: (service?: string) =>
    request<Incident[]>(`/incidents${service ? `?service=${service}` : ''}`),
  incident: (id: string) => request<Incident>(`/incidents/${id}`),
  anomalies: () => request<AnomalyRow[]>('/anomalies'),
  services: () => request<ServiceSummary[]>('/services'),
  timeseries: (service: string, metric: string, minutes = 60) =>
    request<TimeSeries>(`/services/${service}/timeseries?metric=${metric}&minutes=${minutes}`),
  serviceMap: () => request<ServiceMapData>('/service-map'),
  chat: (message: string) =>
    request<ChatReply>('/chat', { method: 'POST', body: JSON.stringify({ message }) }),
  scenarios: () => request<Scenario[]>('/scenarios'),
  activeScenarios: () => request<Record<string, { started_at: string; duration_min: number }>>('/scenarios/active'),
  startScenario: (name: string) =>
    request<{ status: string }>(`/scenarios/${name}/start`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  stopScenario: (name: string) =>
    request<{ status: string }>(`/scenarios/${name}/stop`, { method: 'POST' }),
  stopAllChaos: () => request<{ status: string }>('/chaos/stop', { method: 'POST' }),
};

export { ApiError };
