// Visits every page at phone + desktop size; saves a screenshot, console errors and failed requests.
//   node scripts/audit.mjs <outputFolderName> [page paths...]
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const out = path.resolve("screenshots", process.argv[2] ?? "audit");
const paths = process.argv.slice(3).length ? process.argv.slice(3) : ["/", "/route", "/official", "/map", "/incidents", "/analytics", "/traffic", "/weather", "/hazards", "/hydrology", "/infrastructure", "/observations", "/data-sources", "/system-health", "/settings"];
const sizes = [
  { name: "phone", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 },
  { name: "desktop", viewport: { width: 1440, height: 900 }, isMobile: false, hasTouch: false, deviceScaleFactor: 1 },
];
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
const report = {};
for (const size of sizes) {
  for (const p of paths) {
    const ctx = await browser.newContext({ ...size, geolocation: { latitude: 27.6931, longitude: 85.2811 }, permissions: ["geolocation"], timezoneId: "Asia/Kathmandu" });
    const page = await ctx.newPage();
    const errors = [], failed = [];
    page.on("console", (m) => { if (["error", "warning"].includes(m.type())) errors.push(`${m.type()}: ${m.text().slice(0, 300)}`); });
    page.on("pageerror", (e) => errors.push(`pageerror: ${String(e).slice(0, 300)}`));
    page.on("requestfailed", (r) => failed.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`));
    page.on("response", (r) => { if (r.status() >= 400) failed.push(`${r.status()} ${r.url()}`); });
    try { await page.goto(BASE + p, { waitUntil: "load", timeout: 30000 }); await page.waitForTimeout(5000); } catch (e) { errors.push("goto: " + e.message); }
    const name = `${size.name}${p === "/" ? "-home" : p.replace(/\//g, "-")}.png`;
    for (let i = 0; i < 3; i++) { try { await page.screenshot({ path: path.join(out, name) }); break; } catch (e) { errors.push("screenshot: " + e.message.split("\n")[0]); await page.waitForTimeout(2000); } }
    report[`${size.name} ${p}`] = { errors, failed };
    console.log(size.name, p, "errors:", errors.length, "failed:", failed.length);
    await ctx.close();
  }
}
await browser.close();
await writeFile(path.join(out, "report.json"), JSON.stringify(report, null, 2));
