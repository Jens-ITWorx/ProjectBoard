// Test OIDC provider for the E2E suite (PB-1305). It does what the API needs from a provider: publish a JWKS
// (served by the `oidc` container in compose.e2e.yaml) and sign RS256 access tokens with the matching key.
// The interactive sign-in redirect is not part of it: tests put a signed-in session in sessionStorage.
//
//   node tests/e2e/oidc.mjs keys   creates tests/e2e/.oidc/{key.pem,jwks.json} when missing
//
// The key is generated per checkout, never committed (.oidc/ is ignored) and only trusted by the E2E stack.
import {createPrivateKey, createPublicKey, generateKeyPairSync, sign} from "node:crypto";
import {existsSync, mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

export const OIDC_DIR = join(dirname(fileURLToPath(import.meta.url)), ".oidc");
export const ISSUER = process.env.OIDC_ISSUER || "http://test-issuer.localhost";
export const AUDIENCE = process.env.OIDC_AUDIENCE || "projectboard";
export const CLIENT_ID = process.env.OIDC_CLIENT_ID || "projectboard-web";
const KID = "e2e";

/** Creates the signing key and its JWKS once; later runs reuse them so a running stack keeps trusting them. */
export function ensureKeys() {
  const keyFile = join(OIDC_DIR, "key.pem");
  if (!existsSync(keyFile)) {
    mkdirSync(OIDC_DIR, {recursive: true});
    const {privateKey} = generateKeyPairSync("rsa", {modulusLength: 2048});
    writeFileSync(keyFile, privateKey.export({type: "pkcs8", format: "pem"}), {mode: 0o600});
  }
  const jwk = createPublicKey(createPrivateKey(readFileSync(keyFile))).export({format: "jwk"});
  writeFileSync(join(OIDC_DIR, "jwks.json"), JSON.stringify({keys: [{...jwk, kid: KID, alg: "RS256", use: "sig"}]}));
}

const b64 = value => Buffer.from(typeof value === "string" ? value : JSON.stringify(value)).toString("base64url");

/** A signed access token for `sub`, valid for `ttl` seconds, with the name claim the app shows. */
export function mintToken(sub, name, ttl = 3600) {
  const now = Math.floor(Date.now() / 1000);
  const payload = {iss: ISSUER, aud: AUDIENCE, sub, iat: now, exp: now + ttl, preferred_username: name};
  const input = `${b64({alg: "RS256", kid: KID, typ: "JWT"})}.${b64(payload)}`;
  const signature = sign("sha256", Buffer.from(input), readFileSync(join(OIDC_DIR, "key.pem")));
  return {token: `${input}.${signature.toString("base64url")}`, expiresAt: payload.exp};
}

/** The sessionStorage entry oidc-client-ts reads, so the app starts signed in as this user. */
export function session(sub, name) {
  const {token, expiresAt} = mintToken(sub, name);
  return {
    key: `oidc.user:${ISSUER}:${CLIENT_ID}`,
    value: JSON.stringify({
      access_token: token,
      token_type: "Bearer",
      scope: "openid profile",
      profile: {sub, preferred_username: name, iss: ISSUER, aud: CLIENT_ID},
      expires_at: expiresAt,
    }),
  };
}

if (process.argv[2] === "keys") {
  ensureKeys();
  console.log("Test OIDC keys ready in " + OIDC_DIR);
}
