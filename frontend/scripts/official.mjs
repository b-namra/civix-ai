// Signs in as an official and takes screenshots of /official (phone + desktop).
//   CIVIX_OFFICIAL_USER=... CIVIX_OFFICIAL_PASSWORD=... node scripts/official.mjs <outputFolderName> [light|dark]
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const out = path.resolve("screenshots", process.argv[2] ?? "official");
const theme = process.argv[3] ?? "light";
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
for (const size of [{ name: "phone", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }, { name: "desktop", viewport: { width: 1440, height: 900 } }]) {
  const ctx = await browser.newContext({ ...size, colorScheme: theme });
  const page = await ctx.newPage();
  const problems = [];
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text().slice(0, 200)); });
  page.on("pageerror", (e) => problems.push(String(e).slice(0, 200)));
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });
  const shot = (n) => page.screenshot({ path: path.join(out, `${size.name}-${theme}-${n}.png`) });
  await page.goto(BASE + "/official");
  await page.getByLabel("Username").waitFor();
  await page.waitForTimeout(800);
  await shot("1-login");
  await page.getByLabel("Username").fill(process.env.CIVIX_OFFICIAL_USER);
  await page.getByLabel("Password").fill(process.env.CIVIX_OFFICIAL_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  try { await page.getByRole("complementary", { name: "Road updates panel" }).waitFor({ timeout: 15000 }); } catch { await shot("2-login-failed"); console.log("alert:", await page.getByRole("alert").allTextContents(), problems); throw new Error("sign-in failed"); }
  await page.waitForTimeout(4000);
  await shot("2-signed-in");
  console.log(size.name, problems);
  await ctx.close();
}
await browser.close();
