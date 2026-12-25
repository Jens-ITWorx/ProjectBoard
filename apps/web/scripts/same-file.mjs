// Fails when two files differ: used to check that generated files are up to date.
import {readFileSync} from "node:fs";
const [a, b] = process.argv.slice(2);
const norm = f => readFileSync(f, "utf8").replace(/\r\n/g, "\n");
if (norm(a) !== norm(b)) {
  console.error(`${a} is out of date. Run: npm run types:generate`);
  process.exit(1);
}
console.log(`${a} is up to date.`);
