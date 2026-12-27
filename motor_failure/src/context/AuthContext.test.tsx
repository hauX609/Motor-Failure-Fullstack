import React from "react";
import { describe, it, expect, beforeEach, vi } from "vitest";
import { renderHook, waitFor, act } from "@testing-library/react";
import { AuthProvider, useAuth } from "./AuthContext";

const { getMock, postMock, isMockActiveMock } = vi.hoisted(() => ({
  getMock: vi.fn(),
  postMock: vi.fn(),
  isMockActiveMock: vi.fn(() => false),
}));

vi.mock("@/lib/api-client", () => ({
  default: { get: getMock, post: postMock },
  isMockActive: isMockActiveMock,
}));

function wrapper({ children }: { children: React.ReactNode }) {
  return <AuthProvider>{children}</AuthProvider>;
}

beforeEach(() => {
  localStorage.clear();
  getMock.mockReset();
  postMock.mockReset();
  isMockActiveMock.mockReturnValue(false);
});

describe("AuthProvider / useAuth", () => {
  it("starts logged out when there is no stored token, without calling the API", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
    expect(getMock).not.toHaveBeenCalled();
  });

  it("restores the session when a stored token is still valid", async () => {
    localStorage.setItem("auth_token", "valid-token");
    getMock.mockResolvedValueOnce({ data: { user: { id: "1", email: "a@b.com", role: "operator" } } });

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.user?.email).toBe("a@b.com");
    expect(result.current.token).toBe("valid-token");
  });

  it("clears a stale token when /auth/me rejects, instead of leaving stale state", async () => {
    localStorage.setItem("auth_token", "expired-token");
    getMock.mockRejectedValueOnce(new Error("401"));

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
    expect(localStorage.getItem("auth_token")).toBeNull();
  });

  it("login() posts credentials and returns the email to continue the OTP flow", async () => {
    postMock.mockResolvedValueOnce({ data: { email: "a@b.com" } });
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    const response = await act(() => result.current.login("a@b.com", "password123"));

    expect(postMock).toHaveBeenCalledWith("/auth/login", { identifier: "a@b.com", password: "password123" });
    expect(response).toEqual({ email: "a@b.com" });
  });

  it("verifyOtp() stores the returned bearer token and re-establishes the session", async () => {
    postMock.mockResolvedValueOnce({ data: { access_token: "fresh-token" } });
    getMock.mockResolvedValueOnce({ data: { user: { id: "1", email: "a@b.com" } } });

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(() => result.current.verifyOtp("a@b.com", "123456"));

    expect(localStorage.getItem("auth_token")).toBe("fresh-token");
    expect(result.current.token).toBe("fresh-token");
    expect(result.current.user?.email).toBe("a@b.com");
  });

  it("logout() clears local session state even when the server-side revoke call fails", async () => {
    localStorage.setItem("auth_token", "some-token");
    getMock.mockResolvedValueOnce({ data: { user: { id: "1", email: "a@b.com" } } });
    postMock.mockRejectedValueOnce(new Error("network error"));

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.user).not.toBeNull());

    await act(() => result.current.logout());

    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
    expect(localStorage.getItem("auth_token")).toBeNull();
  });
});
