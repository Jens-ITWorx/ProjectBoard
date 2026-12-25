import {readdir, readFile, writeFile} from "node:fs/promises";
import {gzipSync, gunzipSync} from "node:zlib";

const assets = new URL("../dist/assets/", import.meta.url);
for (const name of await readdir(assets)) {
  if (!/\.(js|css)$/.test(name)) continue;
  const source = await readFile(new URL(name, assets));
  const compressed = gzipSync(source, {level: 9});
  if (!source.equals(gunzipSync(compressed))) throw new Error(name);
  if (compressed.length < source.length) await writeFile(new URL(name + ".gz", assets), compressed);
}
