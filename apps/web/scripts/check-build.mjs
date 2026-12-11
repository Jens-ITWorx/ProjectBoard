import { readdir, readFile } from "node:fs/promises";
import { gzipSync } from "node:zlib";

const budgetBytes = 100 * 1024;
const assets = new URL("../dist/assets/", import.meta.url);
const scripts = (await readdir(assets)).filter(name => name.endsWith(".js"));
if (!scripts.length) throw new Error("No built frontend scripts were found");
const compressed = await Promise.all(scripts.map(async name => gzipSync(await readFile(new URL(name, assets))).length));
const totalBytes = compressed.reduce((total, bytes) => total + bytes, 0);
console.log(`Gzipped JavaScript: ${totalBytes} / ${budgetBytes} bytes`);
if (totalBytes > budgetBytes) throw new Error("Frontend JavaScript exceeds the release budget");
