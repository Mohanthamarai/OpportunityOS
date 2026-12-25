import assert from "node:assert/strict";
import test from "node:test";

// Quick standalone verification of the Phase 8.3.3.2 security rules using TypeScript source check
// (Node 22 runs native TS strip-types or we import compiled JS cleanly — use strip-types if available).
import {
  fromExternalCookieName,
  getCookiePrefix,
  hardenCookieOptions,
  resolveAllowedBffPath,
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
