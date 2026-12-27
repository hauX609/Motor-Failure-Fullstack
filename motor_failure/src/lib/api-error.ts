// Shared helpers for reading error details out of a failed apiClient call.
//
// Every auth page previously repeated `catch (err: any) { err.response?.data?.error
// || err.response?.data?.detail || ... }` with its own `any`. Centralized here
// so there's one typed implementation instead of seven untyped copies.

import axios from "axios";

interface ApiErrorPayload {
  error?: string;
  detail?: string;
  message?: string;
  locked_until?: string;
  cooldown_remaining_seconds?: number;
  requests_last_hour?: number;
  max_per_hour?: number;
}

function getApiErrorPayload(err: unknown): ApiErrorPayload | undefined {
  if (axios.isAxiosError(err)) {
    return err.response?.data as ApiErrorPayload | undefined;
  }
  return undefined;
}

export function getApiErrorStatus(err: unknown): number | undefined {
  return axios.isAxiosError(err) ? err.response?.status : undefined;
}

export function getApiErrorMessage(err: unknown, fallback: string): string {
  const payload = getApiErrorPayload(err);
  return payload?.error || payload?.detail || payload?.message || fallback;
}

export function getApiErrorField<K extends keyof ApiErrorPayload>(err: unknown, field: K): ApiErrorPayload[K] | undefined {
  return getApiErrorPayload(err)?.[field];
}
