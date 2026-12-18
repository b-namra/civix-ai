// End to end: a traveller starts navigating Kalanki -> Thapathali, an official closes a stretch of
// that route, the traveller's page must show the reroute banner, then the official ends the closure.
//   CIVIX_OFFICIAL_USER=... CIVIX_OFFICIAL_PASSWORD=... node scripts/flow.mjs <outputFolderName>
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const API = process.env.API_URL ?? "http://localhost:8000/api/v1";
const out = path.resolve("screenshots", process.argv[2] ?? "flow");
await mkdir(out, { recursive: true });
const args = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];
const browser = await chromium.launch({ args });
const problems = [];
const watch = (page, tag) => {
  page.on("console", (m) => { if (m.type() === "error") problems.push(`${tag} console: ${m.text().slice(0, 200)}`); });
  page.on("pageerror", (e) => problems.push(`${tag} pageerror: ${String(e).slice(0, 200)}`));
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${tag} ${r.status()} ${r.url()}`); });
};

// Where to click: a point 40% along the real planned route.
const plan = await (await fetch(`${API}/routes/plan`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ origin: { lat: 27.6931, lon: 85.2811 }, destination: { lat: 27.6935, lon: 85.3170 }, vehicle: "MOTORCYCLE", mode: "FASTEST" }) })).json();
const line = plan.geometry.coordinates;
const target = line[Math.floor(line.length * 0.4)];
console.log("closing near", target);

// ---- traveller (phone)
const phoneCtx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1, geolocation: { latitude: 27.6931, longitude: 85.2811, accuracy: 15 }, permissions: ["geolocation"], timezoneId: "Asia/Kathmandu" });
const phone = await phoneCtx.newPage();
watch(phone, "phone");
await phone.goto(BASE + "/route");
await phone.getByRole("button", { name: "Where to?" }).click();
await phone.getByPlaceholder("Where to?").fill("Thapathali");
await phone.getByRole("list", { name: "Search results" }).getByRole("button").first().click();
await phone.getByRole("button", { name: /^Choose .* route$/ }).first().click({ timeout: 40000 });
await phone.getByRole("button", { name: "Start" }).click();
await phone.getByLabel("Trip summary").waitFor();
await phone.waitForTimeout(3000);
await phone.screenshot({ path: path.join(out, "1-traveller-navigating.png") });

// ---- official (desktop)
const deskCtx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
const desk = await deskCtx.newPage();
watch(desk, "official");
await desk.goto(BASE + "/official");
await desk.getByLabel("Username").fill(process.env.CIVIX_OFFICIAL_USER);
await desk.getByLabel("Password").fill(process.env.CIVIX_OFFICIAL_PASSWORD);
await desk.getByRole("button", { name: "Sign in" }).click();
await desk.getByRole("complementary", { name: "Road updates panel" }).waitFor();
await desk.waitForTimeout(4000);
const Z = 13, W = 512 * 2 ** Z, mx = (lon) => ((lon + 180) / 360) * W, my = (lat) => (0.5 - Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) / (2 * Math.PI)) * W;
const px = 720 + mx(target[0]) - mx(85.305), py = 450 + my(target[1]) - my(27.691);
await desk.mouse.click(px, py);
const form = desk.getByRole("article", { name: "New road update" });
await form.waitFor({ timeout: 15000 });
await desk.screenshot({ path: path.join(out, "2-official-selected.png") });
const savedAt = Date.now();
await form.getByRole("button", { name: "Save road update" }).click();
await desk.getByRole("status").waitFor();
await desk.waitForTimeout(1500);
await desk.screenshot({ path: path.join(out, "3-official-saved.png") });

// ---- traveller sees it
let seen = false;
try { await phone.getByRole("alert", { name: "Route warning" }).waitFor({ timeout: 60000 }); seen = true; } catch { /* reported below */ }
console.log(seen ? `REROUTE BANNER shown ${((Date.now() - savedAt) / 1000).toFixed(1)} s after saving` : "NO reroute banner within 60 s");
await phone.waitForTimeout(1500);
await phone.screenshot({ path: path.join(out, "4-traveller-reroute.png") });

// ---- end the closure
await desk.getByRole("button", { name: "End now" }).first().click();
await desk.waitForTimeout(2500);
await desk.screenshot({ path: path.join(out, "5-official-ended.png") });
console.log("problems:", problems);
await browser.close();
