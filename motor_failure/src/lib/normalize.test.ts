import { describe, it, expect } from "vitest";
import {
  normalizeAlertSeverity,
  normalizeAlert,
  normalizeAlertsPayload,
  normalizeMotorStatus,
  normalizeMotorsPayload,
  normalizeStatusDistribution,
  normalizeAlertsTrend,
  fillAlertsTrend,
  normalizeFleetOverview,
} from "./normalize";

describe("normalizeAlertSeverity", () => {
  it("maps critical", () => {
    expect(normalizeAlertSeverity("critical")).toBe("critical");
    expect(normalizeAlertSeverity("Critical")).toBe("critical");
  });

  it("maps warning and the backend's 'degrading' synonym", () => {
    expect(normalizeAlertSeverity("warning")).toBe("warning");
    expect(normalizeAlertSeverity("degrading")).toBe("warning");
    expect(normalizeAlertSeverity("Degrading")).toBe("warning");
  });

  it("falls back to info for anything else", () => {
    expect(normalizeAlertSeverity("unknown")).toBe("info");
    expect(normalizeAlertSeverity(undefined)).toBe("info");
    expect(normalizeAlertSeverity(null)).toBe("info");
  });
});

describe("normalizeAlert", () => {
  it("accepts alert_id as a fallback for id", () => {
    const alert = normalizeAlert({ alert_id: 42, motor_id: "M1", message: "test", severity: "Critical" });
    expect(alert?.id).toBe("42");
    expect(alert?.severity).toBe("critical");
  });

  it("accepts timestamp as a fallback for created_at", () => {
    const alert = normalizeAlert({ id: "1", timestamp: "2026-01-01T00:00:00Z" });
    expect(alert?.created_at).toBe("2026-01-01T00:00:00Z");
  });

  it("returns null when there is no usable id", () => {
    expect(normalizeAlert({ motor_id: "M1", message: "no id here" })).toBeNull();
    expect(normalizeAlert({})).toBeNull();
  });
});

describe("normalizeAlertsPayload", () => {
  it("accepts a bare array", () => {
    const result = normalizeAlertsPayload([{ id: "1", severity: "critical" }]);
    expect(result).toHaveLength(1);
  });

  it("accepts {alerts: [...]}", () => {
    const result = normalizeAlertsPayload({ alerts: [{ id: "1" }, { id: "2" }] });
    expect(result).toHaveLength(2);
  });

  it("drops entries without a usable id instead of keeping a broken alert", () => {
    const result = normalizeAlertsPayload([{ id: "1" }, { message: "no id" }, { id: "2" }]);
    expect(result.map((a) => a.id)).toEqual(["1", "2"]);
  });

  it("returns an empty array for an unrecognized shape", () => {
    expect(normalizeAlertsPayload({ unexpected: true })).toEqual([]);
    expect(normalizeAlertsPayload(null)).toEqual([]);
  });
});

describe("normalizeMotorStatus", () => {
  it("maps the backend's capitalized names onto the frontend's lowercase enum", () => {
    expect(normalizeMotorStatus("Optimal")).toBe("healthy");
    expect(normalizeMotorStatus("Degrading")).toBe("warning");
    expect(normalizeMotorStatus("Critical")).toBe("critical");
  });

  it("passes through already-normalized values", () => {
    expect(normalizeMotorStatus("healthy")).toBe("healthy");
    expect(normalizeMotorStatus("inactive")).toBe("inactive");
  });
});

describe("normalizeMotorsPayload", () => {
  it("derives inactive from the active flag even when status says otherwise", () => {
    const result = normalizeMotorsPayload([{ motor_id: "M1", active: 0, status: "Optimal" }]);
    expect(result[0].status).toBe("inactive");
  });

  it("accepts a bare array or {motors: [...]}", () => {
    expect(normalizeMotorsPayload([{ motor_id: "M1" }])).toHaveLength(1);
    expect(normalizeMotorsPayload({ motors: [{ motor_id: "M1" }] })).toHaveLength(1);
  });

  it("drops entries without a usable id", () => {
    const result = normalizeMotorsPayload([{ motor_id: "M1" }, { motor_type: "AC" }]);
    expect(result).toHaveLength(1);
  });
});

describe("normalizeStatusDistribution", () => {
  it("accepts a bare array of {status, count}", () => {
    const result = normalizeStatusDistribution([{ status: "Critical", count: 3 }]);
    expect(result).toEqual([{ status: "Critical", count: 3 }]);
  });

  it("accepts {distribution: [...]}", () => {
    const result = normalizeStatusDistribution({ distribution: [{ status: "Critical", count: 3 }] });
    expect(result).toEqual([{ status: "Critical", count: 3 }]);
  });

  it("accepts a plain {status: count} object and maps backend names onto frontend ones", () => {
    const result = normalizeStatusDistribution({ Optimal: 5, Degrading: 2, Critical: 1 });
    expect(result).toEqual(
      expect.arrayContaining([
        { status: "healthy", count: 5 },
        { status: "warning", count: 2 },
        { status: "critical", count: 1 },
      ])
    );
  });

  it("returns an empty array for null/unrecognized input", () => {
    expect(normalizeStatusDistribution(null)).toEqual([]);
  });
});

describe("normalizeAlertsTrend + fillAlertsTrend", () => {
  it("groups multiple severities on the same day into one count", () => {
    const result = normalizeAlertsTrend([
      { day: "2026-01-01", severity: "Critical", count: 2 },
      { day: "2026-01-01", severity: "Warning", count: 3 },
    ]);
    expect(result).toEqual([{ date: "2026-01-01", count: 5 }]);
  });

  it("sorts by date ascending", () => {
    const result = normalizeAlertsTrend([
      { day: "2026-01-02", count: 1 },
      { day: "2026-01-01", count: 1 },
    ]);
    expect(result.map((r) => r.date)).toEqual(["2026-01-01", "2026-01-02"]);
  });

  it("fillAlertsTrend pads a short series out to 7 days with zeros", () => {
    const result = fillAlertsTrend([]);
    expect(result).toHaveLength(7);
    expect(result.every((r) => r.count === 0)).toBe(true);
  });

  it("fillAlertsTrend leaves an already-complete series untouched", () => {
    const sevenDays = Array.from({ length: 7 }, (_, i) => ({ date: `2026-01-0${i + 1}`, count: i }));
    expect(fillAlertsTrend(sevenDays)).toEqual(sevenDays);
  });
});

describe("normalizeFleetOverview", () => {
  it("derives healthy_motors from active minus warning minus critical when the backend doesn't provide it", () => {
    const result = normalizeFleetOverview({ active_motors: 10, warning_motors: 2, critical_motors: 1 }, []);
    expect(result?.healthy_motors).toBe(7);
  });

  it("prefers an explicit healthy_motors field over the derived value", () => {
    const result = normalizeFleetOverview({ active_motors: 10, healthy_motors: 9 }, []);
    expect(result?.healthy_motors).toBe(9);
  });

  it("falls back to the status distribution when fleet overview has no motor counts", () => {
    const statusDist = [
      { status: "healthy", count: 7 },
      { status: "warning", count: 2 },
      { status: "critical", count: 1 },
    ];
    const result = normalizeFleetOverview({}, statusDist);
    expect(result?.healthy_motors).toBe(7);
    expect(result?.warning_motors).toBe(2);
    expect(result?.critical_motors).toBe(1);
  });

  it("returns undefined for non-object input", () => {
    expect(normalizeFleetOverview(null, [])).toBeUndefined();
    expect(normalizeFleetOverview(undefined, [])).toBeUndefined();
  });
});
