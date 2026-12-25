import assert from "node:assert/strict";
import test from "node:test";

import {
  extractTrustedClientIp,
  fromExternalCookieName,
  getCookiePrefix,
  hardenCookieOptions,
  resolveAllowedBffPath,
  resolveValidatedAppOrigin,
  toExternalCookieName,
  validateSafeInternalRedirect,
  verifySameOriginMutation,
} from "../src/lib/supabase/security.ts";

test("cookie hardening enforces HttpOnly, host-only, Lax, Secure/__Host- on HTTPS prod", () => {
  const prev = process.env.NODE_ENV;
  try {
    process.env.NODE_ENV = "production";
    assert.equal(getCookiePrefix("https://app.opportunityos.example"), "__Host-");
    const prodOpts = hardenCookieOptions(
      { domain: ".opportunityos.example", httpOnly: false, secure: false, sameSite: "none", maxAge: 3600 },
      "https://app.opportunityos.example",
    );
    assert.equal(prodOpts.httpOnly, true);
    assert.equal(prodOpts.secure, true);
    assert.equal(prodOpts.sameSite, "lax");
    assert.equal(prodOpts.path, "/");
    assert.equal("domain" in prodOpts, false);
    assert.equal(prodOpts.maxAge, 3600);

    const ext = toExternalCookieName("sb-proj-auth-token", "__Host-");
    assert.equal(ext, "__Host-sb-proj-auth-token");
    assert.equal(fromExternalCookieName(ext, "__Host-"), "sb-proj-auth-token");

    process.env.NODE_ENV = "development";
    assert.equal(getCookiePrefix("http://localhost:3000"), "");
    const devOpts = hardenCookieOptions({}, "http://localhost:3000");
    assert.equal(devOpts.httpOnly, true);
    assert.equal(devOpts.secure, false);
    assert.equal(devOpts.sameSite, "lax");
  } finally {
    process.env.NODE_ENV = prev;
  }
});

test("production APP_ORIGIN validation rejects missing, HTTP, and malformed origins", () => {
  const prevEnv = process.env.NODE_ENV;
  const prevOrigin = process.env.APP_ORIGIN;
  try {
    process.env.NODE_ENV = "production";
    delete process.env.APP_ORIGIN;
    assert.equal(resolveValidatedAppOrigin("https://evil-host.example/api").ok, false);

    process.env.APP_ORIGIN = "http://app.opportunityos.example";
    assert.equal(resolveValidatedAppOrigin().ok, false);

    process.env.APP_ORIGIN = "not-a-url";
    assert.equal(resolveValidatedAppOrigin().ok, false);

    process.env.APP_ORIGIN = "https://app.opportunityos.example/subpath";
    assert.equal(resolveValidatedAppOrigin().ok, false);

    process.env.APP_ORIGIN = "https://app.opportunityos.example";
    const ok = resolveValidatedAppOrigin();
    assert.equal(ok.ok, true);
    if (ok.ok) {
      assert.equal(ok.origin, "https://app.opportunityos.example");
      assert.equal(ok.isHttpsProd, true);
    }

    process.env.NODE_ENV = "development";
    delete process.env.APP_ORIGIN;
    const dev = resolveValidatedAppOrigin("http://localhost:3000/api/auth/login");
    assert.equal(dev.ok, true);
    if (dev.ok) {
      assert.equal(dev.origin, "http://localhost:3000");
      assert.equal(dev.isHttpsProd, false);
    }
  } finally {
    process.env.NODE_ENV = prevEnv;
    if (prevOrigin === undefined) delete process.env.APP_ORIGIN;
    else process.env.APP_ORIGIN = prevOrigin;
  }
});

test("trusted client IP ignores spoofed headers unless edge proxy flag is enabled", () => {
  const prev = process.env.TRUST_INCOMING_PROXY_HEADERS;
  try {
    delete process.env.TRUST_INCOMING_PROXY_HEADERS;
    assert.equal(
      extractTrustedClientIp(new Headers({ "x-forwarded-for": "1.2.3.4", "x-real-ip": "5.6.7.8" })),
      null,
    );

    process.env.TRUST_INCOMING_PROXY_HEADERS = "true";
    assert.equal(
      extractTrustedClientIp(new Headers({ "x-forwarded-for": "1.2.3.4, 203.0.113.10" })),
      "203.0.113.10",
    );
    assert.equal(
      extractTrustedClientIp(new Headers({ "x-real-ip": "198.51.100.5" })),
      "198.51.100.5",
    );
    assert.equal(
      extractTrustedClientIp(new Headers({ "x-forwarded-for": "not-an-ip-address" })),
      null,
    );
  } finally {
    if (prev === undefined) delete process.env.TRUST_INCOMING_PROXY_HEADERS;
    else process.env.TRUST_INCOMING_PROXY_HEADERS = prev;
  }
});

test("CSRF same-origin verification blocks foreign and missing Origin on unsafe methods", () => {
  const expected = "https://app.opportunityos.example";
  assert.equal(verifySameOriginMutation("GET", new Headers(), expected).ok, true);
  assert.equal(
    verifySameOriginMutation("POST", new Headers({ Origin: expected }), expected).ok,
    true,
  );
  assert.equal(verifySameOriginMutation("POST", new Headers(), expected).ok, false);
  assert.equal(
    verifySameOriginMutation("POST", new Headers({ Origin: "https://evil.example" }), expected).ok,
    false,
  );
  assert.equal(
    verifySameOriginMutation(
      "PATCH",
      new Headers({ Origin: expected, "Sec-Fetch-Site": "cross-site" }),
      expected,
    ).ok,
    false,
  );
});

test("open redirect validation rejects external and protocol-relative targets", () => {
  assert.equal(validateSafeInternalRedirect("/saved?tab=1"), "/saved?tab=1");
  assert.equal(validateSafeInternalRedirect("https://evil.example"), "/");
  assert.equal(validateSafeInternalRedirect("//evil.example"), "/");
  assert.equal(validateSafeInternalRedirect("/\\evil.example"), "/");
  assert.equal(validateSafeInternalRedirect("javascript:alert(1)"), "/");
  assert.equal(validateSafeInternalRedirect(null), "/");
});

test("BFF path allowlist blocks traversal and non-allowlisted prefixes", () => {
  assert.equal(resolveAllowedBffPath(["me"]), "/api/v1/me");
  assert.equal(resolveAllowedBffPath(["me", "saved"]), "/api/v1/me/saved");
  assert.equal(
    resolveAllowedBffPath(["organizer", "submissions"]),
    "/api/v1/organizer/submissions",
  );
  assert.equal(resolveAllowedBffPath(["admin", "overview"]), "/api/v1/admin/overview");
  assert.equal(resolveAllowedBffPath(["health"]), null);
  assert.equal(resolveAllowedBffPath(["me", "..", "health"]), null);
  assert.equal(resolveAllowedBffPath(["me", "%2e%2e", "health"]), null);
  assert.equal(resolveAllowedBffPath([".."]), null);
  assert.equal(resolveAllowedBffPath([]), null);
});
