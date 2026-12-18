// A real trip, Kalanki to Thapathali, on phone and desktop. Saves a screenshot per step plus console/network problems.
//   node scripts/trip.mjs <outputFolderName> [light|dark] [destination]
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const out = path.resolve("screenshots", process.argv[2] ?? "trip");
const theme = process.argv[3] ?? "light";
const DEST = process.argv[4] ?? "Thapathali";
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
const sizes = [
  { name: "phone", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  { name: "desktop", viewport: { width: 1440, height: 900 }, isMobile: false, hasTouch: false },
];
const report = {};
for (const size of sizes.filter((s) => !process.env.ONLY || s.name === process.env.ONLY)) {
  const ctx = await browser.newContext({ ...size, deviceScaleFactor: 1, colorScheme: theme, geolocation: { latitude: 27.6931, longitude: 85.2811, accuracy: 15 }, permissions: ["geolocation"], timezoneId: "Asia/Kathmandu" });
  const page = await ctx.newPage();
  const problems = [];
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text().slice(0, 300)}`); });
  page.on("pageerror", (e) => problems.push(`pageerror: ${(e.stack ?? String(e)).slice(0, 900)}`));
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });
  page.on("requestfailed", (r) => { if (!/ERR_ABORTED/.test(r.failure()?.errorText ?? "")) problems.push(`failed ${r.url()}`); });
  const shot = async (n) => { for (let i = 0; i < 3; i++) { try { await page.screenshot({ path: path.join(out, `${size.name}-${theme}-${n}.png`) }); return; } catch { await page.waitForTimeout(1500); } } };
  const step = async (n, fn) => { try { await fn(); await page.waitForTimeout(2500); } catch (e) { problems.push(`STEP ${n} FAILED: ${e.message.split("\n")[0]}`); } await shot(n); };
  await page.goto(BASE + "/route", { waitUntil: "load" });
  await step("1-home", () => page.getByRole("button", { name: "Where to?" }).waitFor({ timeout: 20000 }));
  await step("2-search", async () => { await page.getByRole("button", { name: "Where to?" }).click(); await page.getByPlaceholder("Where to?").fill(DEST); await page.getByRole("list", { name: "Search results" }).getByRole("button").first().waitFor({ timeout: 15000 }); });
  await step("3-choose", async () => { await page.getByRole("list", { name: "Search results" }).getByRole("button").first().click(); await page.getByRole("button", { name: /^Choose .* route$/ }).first().waitFor({ timeout: 30000 }); });
  await step("4-preview", async () => { await page.getByRole("button", { name: /^Choose .* route$/ }).first().click(); await page.getByRole("button", { name: "Start" }).waitFor({ timeout: 10000 }); });
  await step("5-navigation", async () => { await page.getByRole("button", { name: "Start" }).click(); await page.getByLabel("Trip summary").waitFor({ timeout: 15000 }); });
  report[size.name] = problems;
  console.log(size.name, problems);
  await ctx.close();
}
await browser.close();
await writeFile(path.join(out, "report.json"), JSON.stringify(report, null, 2));
