/// <reference types="vitest/config" />
import {fileURLToPath} from "node:url";
import {defineConfig, type Plugin} from "vite";

const proxy = {"/api": process.env.PROJECTBOARD_API_PROXY || "http://127.0.0.1:18080"};
// react-router 7 only exports its development build. Production builds use the
// matching production bundle that ships in the same package, without dev-only warnings.
const reactRouterProduction = fileURLToPath(
  new URL("./node_modules/react-router/dist/production/index.mjs", import.meta.url),
);
// The language catalogs load on demand, so index.html does not reference them, but nothing can show before the one on
// screen is there. public/lang.js fetches that one along with the app and the other one when the browser is idle. Their
// names in index.html also let the service worker (sw.js) precache both for offline use.
const preloadCatalog: Plugin = {
  name: "preload-catalog",
  apply: "build",
  transformIndexHtml: {
    order: "post",
    handler(_html, context) {
      const attrs: Record<string, string | boolean> = {src: "/lang.js", async: true};
      for (const chunk of Object.values(context.bundle ?? {})) {
        const lang = chunk.type === "chunk" && /\/src\/i18n\/(en|nl)\.ts$/.exec(chunk.facadeModuleId ?? "")?.[1];
        if (lang) attrs["data-" + lang] = "/" + chunk.fileName;
      }
      return [{tag: "script", attrs, injectTo: "head-prepend" as const}];
    },
  },
};
export default defineConfig(({command}) => ({
  plugins: [preloadCatalog],
  resolve: command === "build" ? {alias: [{find: /^react-router$/, replacement: reactRouterProduction}]} : {},
  build: {
    manifest: true,
    target: "es2022",
    minify: "terser",
    terserOptions: {
      ecma: 2020,
      // oidc-client-ts only logs when an application gives it a logger, which this one does not.
      compress: {passes: 2, pure_funcs: ["logger2.debug", "logger2.info", "this._logger.debug", "this._logger.info"]},
      format: {comments: false},
    },
  },
  server: {proxy},
  preview: {proxy},
  test: {include: ["src/**/*.test.{ts,tsx}"], environment: "node", setupFiles: ["src/i18n/testCatalogs.ts"]},
}));
