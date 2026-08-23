// Types mirroring the backend API (services/api/app).

export interface PropagationStep {
  service: string;
  effect: string;
}

export interface Evidence {
  type: 'log_template' | 'span' | 'metric' | 'deploy_event' | 'anomaly' | string;
  ref: string;
  excerpt: string;
  timestamp: string | null;
  meta?: Record<string, unknown>;
}

export interface ServiceStats {
  service: string;
  requests: number;
  error_rate: number;
  p95_ms: number;
  memory_mb: number | null;
}

export interface MetricsSnapshot {
  window_start: string;
  window_end: string;
  target: ServiceStats;
  target_baseline: ServiceStats;
  neighbors: ServiceStats[];
}

export interface Incident {
  id: string;
  created_at: string;
  detected_at: string;
  window_start: string;
  window_end: string;
  service: string;
  root_service: string;
  status: string;
  root_cause: string;
  cause_category: string;
  confidence: number;
  narrative: string;
  propagation: PropagationStep[];
  evidence: Evidence[];
  metrics: MetricsSnapshot | null;
  suggested_action: string;
  postmortem: string;
  trigger: string;
  prompt_version: string;
  model: string;
  latency_ms: number;
}

export interface ServiceSummary {
  service: string;
  requests_5m: number;
  error_rate: number;
  p95_ms: number;
  memory_mb: number | null;
  status: string;
}

export interface ServiceMapData {
  nodes: ServiceSummary[];
  edges: { caller: string; callee: string; calls: number; errors: number }[];
}

export interface TimeSeries {
  service: string;
  metric: string;
  unit: string;
  points: { minute: string; value: number }[];
}

export interface Scenario {
  name: string;
  title: string;
  injection: {
    type: string;
    target: string;
    duration_min: number;
    rate?: number;
    latency_ms?: number;
    leak_mb?: number;
    cpu_ms?: number;
    proxy?: string | null;
  };
  expected: { root_service: string; cause_category: string };
  notes?: string;
}

export interface AnomalyRow {
  timestamp: string;
  service: string;
  metric_name: string;
  observed: number;
  baseline: number;
  z_score: number;
  direction: string;
}

export interface ChatReply {
  answer: string;
  incident_id: string | null;
  service: string | null;
}
