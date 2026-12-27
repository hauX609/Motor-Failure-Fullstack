import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

// RUNTIME's flags (enableMock in particular) are computed once at module
// load from import.meta.env, so each test needs its own fresh module
// instance with its own env stubbed first -- vi.resetModules() + a dynamic
// import is what makes that possible instead of testing a stale singleton.
async function loadRuntime() {
  vi.resetModules();
  return import("./runtime");
}

describe("RUNTIME.enableMock", () => {
  beforeEach(() => {
    vi.unstubAllEnvs();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("is on in development when VITE_USE_MOCK_DATA=true", async () => {
    vi.stubEnv("PROD", false);
    vi.stubEnv("VITE_APP_ENV", "development");
    vi.stubEnv("VITE_USE_MOCK_DATA", "true");
    const { RUNTIME } = await loadRuntime();
    expect(RUNTIME.enableMock).toBe(true);
  });

  it("is forced off in a production build even when VITE_USE_MOCK_DATA=true", async () => {
    vi.stubEnv("PROD", true);
    vi.stubEnv("VITE_USE_MOCK_DATA", "true");
    const { RUNTIME } = await loadRuntime();
    expect(RUNTIME.isProductionLike).toBe(true);
    expect(RUNTIME.enableMock).toBe(false);
  });

  it("is forced off when VITE_APP_ENV=production even if PROD itself is false", async () => {
    vi.stubEnv("PROD", false);
    vi.stubEnv("VITE_APP_ENV", "production");
    vi.stubEnv("VITE_USE_MOCK_DATA", "true");
    const { RUNTIME } = await loadRuntime();
    expect(RUNTIME.enableMock).toBe(false);
  });

  it("the production gate can only be lifted by the explicit opt-in flag", async () => {
    vi.stubEnv("PROD", true);
    vi.stubEnv("VITE_USE_MOCK_DATA", "true");
    vi.stubEnv("VITE_ALLOW_MOCK_IN_PROD", "true");
    const { RUNTIME } = await loadRuntime();
    expect(RUNTIME.enableMock).toBe(true);
  });

  it("stays off when VITE_USE_MOCK_DATA is unset, regardless of environment", async () => {
    vi.stubEnv("PROD", false);
    vi.stubEnv("VITE_APP_ENV", "development");
    const { RUNTIME } = await loadRuntime();
    expect(RUNTIME.enableMock).toBe(false);
  });
});

describe("validateFrontendConfig", () => {
  beforeEach(() => {
    vi.unstubAllEnvs();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("throws in production if VITE_API_BASE_URL is missing", async () => {
    vi.stubEnv("PROD", true);
    vi.stubEnv("VITE_API_BASE_URL", "");
    const { validateFrontendConfig } = await loadRuntime();
    expect(() => validateFrontendConfig()).toThrow(/VITE_API_BASE_URL/);
  });

  it("does not throw in development even with no VITE_API_BASE_URL set (a default is used)", async () => {
    vi.stubEnv("PROD", false);
    vi.stubEnv("VITE_APP_ENV", "development");
    const { validateFrontendConfig } = await loadRuntime();
    expect(() => validateFrontendConfig()).not.toThrow();
  });

  it("does not throw in production when a real API base URL is set", async () => {
    vi.stubEnv("PROD", true);
    vi.stubEnv("VITE_API_BASE_URL", "https://api.example.com");
    const { validateFrontendConfig } = await loadRuntime();
    expect(() => validateFrontendConfig()).not.toThrow();
  });
});
