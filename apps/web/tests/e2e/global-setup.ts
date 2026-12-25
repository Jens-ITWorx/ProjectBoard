// Prepares the running E2E stack: a fresh workspace owned by the test owner, a second admin who reviews
// evidence (verification needs an independent reviewer), and both display names. Runs once per suite.
import {execFileSync} from "node:child_process";
import {dirname, resolve} from "node:path";
import {fileURLToPath} from "node:url";
import {ensureKeys, mintToken} from "./oidc.mjs";
import {BASE_URL, OWNER, REVIEWER} from "./env";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../../..");
const project = process.env.E2E_COMPOSE_PROJECT || "pb-e2e";

function compose(...args: string[]) {
  const files = ["-f", "compose.yaml", "-f", "compose.e2e.yaml"];
  return execFileSync("docker", ["compose", "-p", project, ...files, ...args], {cwd: root, encoding: "utf8"}).trim();
}

export default async function globalSetup() {
  ensureKeys();
  // The web container has no health check, so on a busy machine nginx can still be starting when Compose returns.
  let ready = await fetch(BASE_URL + "/").catch(() => null);
  for (let tries = 0; !ready?.ok && tries < 30; tries++) {
    await new Promise(done => setTimeout(done, 1000));
    ready = await fetch(BASE_URL + "/").catch(() => null);
  }
  if (!ready?.ok) throw new Error(`E2E stack not reachable at ${BASE_URL}; start it first (see docs/TESTING.md).`);

  const wid = compose("exec", "-T", "api", "python", "-m", "projectboard.provision", `E2E ${Date.now()}`, OWNER.sub);
  if (!/^[0-9a-f-]{36}$/.test(wid)) throw new Error("Provisioning returned no workspace id: " + wid);
  // Seed the reviewer directly for the independent review checks. Values are fixed test identifiers, not input.
  compose(
    "exec",
    "-T",
    "db",
    "psql",
    "-v",
    "ON_ERROR_STOP=1",
    "-U",
    "projectboard",
    "-d",
    "projectboard",
    "-c",
    `INSERT INTO membership (id, workspace_id, subject, role) VALUES (gen_random_uuid(), '${wid}', '${REVIEWER.sub}', 'admin') ON CONFLICT DO NOTHING`,
  );
  for (const user of [OWNER, REVIEWER]) {
    const res = await fetch(BASE_URL + "/api/v1/me/profile", {
      method: "POST",
      headers: {Authorization: "Bearer " + mintToken(user.sub, user.name).token},
    });
    if (!res.ok) throw new Error(`Profile for ${user.sub} failed: ${res.status}`);
  }
  // Workers inherit environment variables set here.
  process.env.E2E_WID = wid;
}
