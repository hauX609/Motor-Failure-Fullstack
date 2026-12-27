import { describe, it, expect } from "vitest";
import { AxiosError, AxiosHeaders } from "axios";
import { getApiErrorMessage, getApiErrorStatus, getApiErrorField } from "./api-error";

function makeAxiosError(status: number, data: Record<string, unknown>): AxiosError {
  return new AxiosError("Request failed", String(status), undefined, undefined, {
    status,
    statusText: "Error",
    data,
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

describe("getApiErrorMessage", () => {
  it("prefers 'error' over 'detail' and 'message'", () => {
    const err = makeAxiosError(400, { error: "Specific error", detail: "Generic detail", message: "Generic message" });
    expect(getApiErrorMessage(err, "fallback")).toBe("Specific error");
  });

  it("falls back to 'detail' when there is no 'error' field", () => {
    const err = makeAxiosError(400, { detail: "Generic detail" });
    expect(getApiErrorMessage(err, "fallback")).toBe("Generic detail");
  });

  it("uses the provided fallback when the response has no recognized error field", () => {
    const err = makeAxiosError(500, {});
    expect(getApiErrorMessage(err, "fallback")).toBe("fallback");
  });

  it("uses the fallback for a non-axios error (e.g. a network failure with no response)", () => {
    expect(getApiErrorMessage(new Error("Network Error"), "fallback")).toBe("fallback");
    expect(getApiErrorMessage("not even an Error object", "fallback")).toBe("fallback");
  });
});

describe("getApiErrorStatus", () => {
  it("reads the HTTP status off an axios error", () => {
    const err = makeAxiosError(429, {});
    expect(getApiErrorStatus(err)).toBe(429);
  });

  it("returns undefined for a non-axios error", () => {
    expect(getApiErrorStatus(new Error("boom"))).toBeUndefined();
  });
});

describe("getApiErrorField", () => {
  it("reads an arbitrary field out of the error payload", () => {
    const err = makeAxiosError(429, { cooldown_remaining_seconds: 42 });
    expect(getApiErrorField(err, "cooldown_remaining_seconds")).toBe(42);
  });

  it("returns undefined when the field is absent", () => {
    const err = makeAxiosError(429, {});
    expect(getApiErrorField(err, "locked_until")).toBeUndefined();
  });
});
