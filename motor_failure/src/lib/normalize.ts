// Shared payload-normalization helpers.
//
// The backend's JSON shapes vary slightly across endpoints and have shifted
// over time (e.g. "Optimal"/"Degrading"/"Critical" vs. "healthy"/"warning"/
// "critical", or a bare array vs. {alerts: [...]}). These were previously
// copy-pasted with slightly different edge-case handling in DashboardPage,
// MotorsPage, and AlertsPage -- fixing a mapping bug in one place and
// forgetting the other two was a real risk. Centralized here so there's one
// implementation to test and one place to fix.

import type { Alert, AlertTrend, FleetOverview, Motor, StatusDistribution } from "@/types/dto";

export function normalizeAlertSeverity(severity: unknown): Alert["severity"] {
  const s = String(severity ?? "").toLowerCase();
  if (s === "critical") return "critical";
  if (s === "warning" || s === "degrading") return "warning";
  return "info";
}

/** Normalizes one alert-shaped object. Returns null if it has no usable id. */
export function normalizeAlert(a: unknown): Alert | null {
  const raw = (a ?? {}) as Record<string, unknown>;
  const id = String(raw.id ?? raw.alert_id ?? "").trim();
  if (!id) return null;

  return {
    id,
    motor_id: String(raw.motor_id ?? ""),
    motor_name: raw.motor_name as string | undefined,
    severity: normalizeAlertSeverity(raw.severity),
    message: String(raw.message ?? ""),
    acknowledged: Boolean(raw.acknowledged),
    created_at: String(raw.created_at ?? raw.timestamp ?? new Date().toISOString()),
  };
}

/** Accepts a bare array or `{alerts: [...]}`; drops entries with no usable id. */
export function normalizeAlertsPayload(payload: unknown): Alert[] {
  const raw = Array.isArray(payload)
    ? payload
    : Array.isArray((payload as Record<string, unknown>)?.alerts)
      ? ((payload as Record<string, unknown>).alerts as unknown[])
      : [];

  return raw.map(normalizeAlert).filter((a): a is Alert => a !== null);
}

export function normalizeMotorStatus(status: unknown): Motor["status"] {
  const s = String(status ?? "").toLowerCase();
  if (s === "optimal" || s === "healthy") return "healthy";
  if (s === "degrading" || s === "warning") return "warning";
  if (s === "critical") return "critical";
  if (s === "inactive") return "inactive";
  return "healthy";
}

/** Accepts a bare array or `{motors: [...]}`; drops entries with no usable id. */
export function normalizeMotorsPayload(payload: unknown): Motor[] {
  const raw = Array.isArray(payload)
    ? payload
    : Array.isArray((payload as Record<string, unknown>)?.motors)
      ? ((payload as Record<string, unknown>).motors as unknown[])
      : [];

  return raw
    .map((m) => {
      const raw = (m ?? {}) as Record<string, unknown>;
      const id = String(raw.id ?? raw.motor_id ?? "").trim();
      if (!id) return null;
      const isInactive = Number(raw.active) === 0 || String(raw.status ?? "").toLowerCase() === "inactive";
      return {
        id,
        name: String(raw.name ?? raw.motor_name ?? id),
        status: isInactive ? "inactive" : normalizeMotorStatus(raw.status ?? raw.latest_status),
        location: raw.location as string | undefined,
        model: (raw.model ?? raw.motor_type) as string | undefined,
      } as Motor;
    })
    .filter((m): m is Motor => m !== null);
}

/**
 * Accepts: an array of {status, count}; {distribution: [...]}; or a plain
 * {status: count} object (e.g. {Optimal: 5, Critical: 1}), mapping backend
 * status names ("Optimal"/"Degrading") onto the frontend's own
 * ("healthy"/"warning"). Any other key (e.g. "critical", "inactive") passes
 * through unchanged.
 */
export function normalizeStatusDistribution(value: unknown): StatusDistribution[] {
  if (Array.isArray(value)) {
    return value.map((entry) => ({
      status: String((entry as Record<string, unknown>)?.status ?? "Unknown"),
      count: Number((entry as Record<string, unknown>)?.count ?? 0),
    }));
  }

  const distribution = value && typeof value === "object" ? (value as Record<string, unknown>).distribution : undefined;
  if (Array.isArray(distribution)) {
    return distribution.map((entry) => ({
      status: String((entry as Record<string, unknown>)?.status ?? "Unknown"),
      count: Number((entry as Record<string, unknown>)?.count ?? 0),
    }));
  }

  const source =
    value && typeof value === "object" ? (distribution && typeof distribution === "object" ? distribution : value) : null;
  if (source && typeof source === "object") {
    return Object.entries(source as Record<string, unknown>).map(([status, count]) => {
      const key = status.toLowerCase();
      const normalizedStatus = key === "optimal" ? "healthy" : key === "degrading" ? "warning" : key;
      return { status: normalizedStatus, count: Number(count ?? 0) };
    });
  }

  return [];
}

/** Accepts a bare array or `{trend: [...]}` of `{day|date, severity, count}` rows, grouped by day. */
export function normalizeAlertsTrend(value: unknown): AlertTrend[] {
  const raw = Array.isArray(value)
    ? value
    : value && typeof value === "object" && Array.isArray((value as Record<string, unknown>).trend)
      ? ((value as Record<string, unknown>).trend as unknown[])
      : [];

  if (!raw.length) return [];

  const grouped = new Map<string, number>();
  for (const row of raw) {
    const r = row as Record<string, unknown>;
    const date = String(r?.date ?? r?.day ?? "");
    if (!date) continue;
    grouped.set(date, (grouped.get(date) ?? 0) + Number(r?.count ?? 0));
  }

  return Array.from(grouped.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, count]) => ({ date, count }));
}

/** Pads a trend series out to the trailing N days (default 7), filling gaps with 0. */
export function fillAlertsTrend(points: AlertTrend[], days = 7): AlertTrend[] {
  if (points.length >= days) return points;

  const byDate = new Map(points.map((item) => [item.date, item.count]));
  const today = new Date();
  return Array.from({ length: days }).map((_, idx) => {
    const d = new Date(today);
    d.setDate(today.getDate() - (days - 1 - idx));
    const date = d.toISOString().slice(0, 10);
    return { date, count: Number(byDate.get(date) ?? 0) };
  });
}

export function normalizeFleetOverview(value: unknown, statusDist: StatusDistribution[]): FleetOverview | undefined {
  if (!value || typeof value !== "object") return undefined;

  const data = value as Record<string, unknown>;
  const statusMap = new Map(statusDist.map((s) => [s.status.toLowerCase(), Number(s.count || 0)]));
  const statusTotal = Array.from(statusMap.values()).reduce((sum, n) => sum + Number(n || 0), 0);

  const activeMotors = Number(data.active_motors ?? 0);
  const warningMotors = Number(data.warning_motors ?? statusMap.get("warning") ?? statusMap.get("degrading") ?? 0);
  const criticalMotors = Number(data.critical_motors ?? statusMap.get("critical") ?? 0);
  const healthyFromData = data.healthy_motors;
  const healthyFromStatus = statusMap.get("healthy") ?? statusMap.get("optimal");
  const healthyMotors =
    healthyFromData !== undefined && healthyFromData !== null
      ? Number(healthyFromData)
      : healthyFromStatus !== undefined && (statusTotal > 0 || activeMotors === 0)
        ? Number(healthyFromStatus)
        : Math.max(0, activeMotors - warningMotors - criticalMotors);
  const inactiveMotors = Number(statusMap.get("inactive") ?? 0);

  return {
    total_motors: Number(data.total_motors ?? activeMotors + inactiveMotors),
    active_motors: activeMotors,
    healthy_motors: healthyMotors,
    warning_motors: warningMotors,
    critical_motors: criticalMotors,
    total_alerts: Number(data.total_alerts ?? data.open_alerts ?? 0),
    unacknowledged_alerts: Number(data.unacknowledged_alerts ?? data.open_alerts ?? 0),
  };
}
