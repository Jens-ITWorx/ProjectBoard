// PB-1204: writes the nginx security headers. Usage: node scripts/security-headers.mjs > security-headers.conf
// The CSP allows the OIDC provider (VITE_OIDC_ISSUER) for token calls and the hidden silent-renew iframe, and
// frame-ancestors 'self' so that iframe, which ends on our own origin, may show the app's callback page.
const issuer = process.env.VITE_OIDC_ISSUER || "";
let provider = "";
if (issuer) {
  try {
    provider = new URL(issuer).origin;
  } catch {
    console.error(`VITE_OIDC_ISSUER is not a URL: ${issuer}`);
    process.exit(1);
  }
}
const extra = provider ? ` ${provider}` : "";
const csp = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "font-src 'self'",
  `connect-src 'self'${extra}`,
  `frame-src 'self'${extra}`,
  "frame-ancestors 'self'",
  "form-action 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "worker-src 'self'",
  "manifest-src 'self'",
].join("; ");
const headers = {
  "Content-Security-Policy": csp,
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "SAMEORIGIN",
};
for (const [name, value] of Object.entries(headers)) console.log(`add_header ${name} "${value}" always;`);
