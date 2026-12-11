import { defineConfig } from "vite";

const proxy = { "/api": process.env.PROJECTBOARD_API_PROXY || "http://127.0.0.1:18080" };
export default defineConfig({ server: { proxy }, preview: { proxy } });
