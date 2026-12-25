import {readdir, readFile} from "node:fs/promises";
import {gzipSync} from "node:zlib";

// PB-1606. Measured with OIDC enabled. Freeze the limits rather than recalculating them from each new build.
// Rebaselined once on f38b86b plus the startup split (M13) and the react-router production build: startup
// tightened from 157052, total raised from 200745 because a lazy split moves bytes into separate chunks.
const baseline = {startup: 150077, total: 211609};
const dist = new URL("../dist/", import.meta.url);
const manifest = JSON.parse(await readFile(new URL(".vite/manifest.json", dist), "utf8"));
const initial = new Set();
const seen = new Set();
function visit(id) {
  if (seen.has(id)) return;
  seen.add(id);
  const asset = manifest[id];
  if (!asset) throw new Error(`Missing Vite import ${id}`);
  if (asset.file.endsWith(".js")) initial.add(asset.file);
  for (const dependency of asset.imports ?? []) visit(dependency);
}
for (const [id, asset] of Object.entries(manifest)) {
  if (asset.isEntry) visit(id);
}
if (!initial.size) throw new Error("Missing startup JavaScript");
const files = await readdir(new URL("assets/", dist));
const scripts = files.filter(name => name.endsWith(".js")).map(name => "assets/" + name);
const sizes = new Map(
  await Promise.all(scripts.map(async path => [path, gzipSync(await readFile(new URL(path, dist))).length])),
);
function sum(paths) {
  let total = 0;
  for (const path of paths) {
    if (!sizes.has(path)) throw new Error(`Missing built script ${path}`);
    total += sizes.get(path);
  }
  return total;
}
// Nothing shows before the texts of one language are there, so the larger catalog is part of the start.
const catalogs = ["src/i18n/en.ts", "src/i18n/nl.ts"].map(id => {
  if (!manifest[id]) throw new Error(`Missing language catalog ${id}`);
  return manifest[id].file;
});
if (catalogs.some(file => initial.has(file))) throw new Error("A language catalog is part of the startup script");
const page = await readFile(new URL("index.html", dist), "utf8");
if (catalogs.some(file => !page.includes("/" + file))) throw new Error("index.html does not name both catalogs");
const bytes = {startup: sum(initial) + Math.max(...catalogs.map(file => sum([file]))), total: sum(scripts)};
for (const [name, measured] of Object.entries(bytes)) {
  const limit = Math.floor((baseline[name] * 105) / 100);
  console.log(`Gzipped JavaScript (${name}) ${measured} / ${limit} bytes`);
  if (measured > limit) process.exitCode = 1;
}
