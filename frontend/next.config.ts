import type { NextConfig } from "next";

// The browser talks to the API through this same origin (/api/v1/*), so auth cookies stay
// first-party (SameSite=Lax) and no CORS credentials are needed in production.
const apiOrigin = process.env.QS_API_ORIGIN ?? "http://127.0.0.1:8000";

const isDev = process.env.NODE_ENV !== "production";
// Everything is same-origin: the API is proxied under /api/v1 and fonts are self-hosted by next/font.
// Next.js inlines its bootstrap scripts, so 'unsafe-inline' is needed for scripts until nonces are adopted;
// the dev server additionally needs 'unsafe-eval'. Nothing may frame the app (clickjacking).
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self'${isDev ? " ws:" : ""}`,
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(process.env.QS_HSTS === "true" ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(self), microphone=(), geolocation=(self)" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  // Set QS_HSTS=true only when served over HTTPS (staging / production).
  ...(process.env.QS_HSTS === "true" ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }] : []),
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Container builds set NEXT_OUTPUT=standalone (see infra/docker); local `next start` uses the default output.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
