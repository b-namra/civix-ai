// Screenshots of every /route screen, on a phone (390x844) and a desktop (1440x900).
//
//   npm run screenshots
//
// Needs the API (port 8000) and the web app (port 3000) running, with the road
// network and places imported. Pictures go to frontend/screenshots/<time>/.
//
// Options (environment variables):
//   BASE_URL=http://localhost:3000   where the web app runs
//   SHOT_FROM=27.6931,85.2811        the pretend GPS position (Kalanki)
//   SHOT_TO=Thapathali               what to type in "Where to?"
//   SHOT_WAIT_REROUTE=120            seconds to wait for a reroute banner; close a road on
//                                    the route from /official in another tab while it waits.
//                                    0 (the default) skips that picture.
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const BASE = process.env.BASE_URL ?? "http://localhost:3000";
const [lat, lon] = (process.env.SHOT_FROM ?? "27.6931,85.2811").split(",").map(Number);
const DESTINATION = process.env.SHOT_TO ?? "Thapathali";
const WAIT_REROUTE = Number(process.env.SHOT_WAIT_REROUTE ?? 0);
const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const outDir = path.resolve("screenshots", stamp);

const sizes = [
  { name: "phone", viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true },
  { name: "desktop", viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, isMobile: false, hasTouch: false },
];

const settle = (page, ms = 2500) => page.waitForTimeout(ms);

async function run(browser, size, theme) {
  const context = await browser.newContext({
    viewport: size.viewport, deviceScaleFactor: size.deviceScaleFactor, isMobile: size.isMobile, hasTouch: size.hasTouch,
    colorScheme: theme, geolocation: { latitude: lat, longitude: lon, accuracy: 15 }, permissions: ["geolocation"], timezoneId: "Asia/Kathmandu",
  });
  const page = await context.newPage();
  const shot = async (name) => {
    const file = path.join(outDir, `${size.name}-${theme}-${name}.png`);
    await page.screenshot({ path: file });
    console.log("saved", path.relative(process.cwd(), file));
  };

  await page.goto(`${BASE}/route`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Where to?" }).waitFor();
  await settle(page, 4000);
  await shot("1-home");

  await page.getByRole("button", { name: "Where to?" }).click();
  await page.getByPlaceholder("Where to?").fill(DESTINATION);
  await page.getByRole("list", { name: "Search results" }).getByRole("button").first().waitFor({ timeout: 15_000 });
  await shot("2-search");

  await page.getByRole("button", { name: "Choose on map" }).click();
  await settle(page, 1500);
  await shot("3-pick-on-map");
  await page.getByRole("button", { name: "Back to search" }).click();
  await page.getByPlaceholder("Where to?").fill(DESTINATION);
  await page.getByRole("list", { name: "Search results" }).getByRole("button").first().click();

  await page.getByRole("button", { name: /^Choose .* route$/ }).waitFor({ timeout: 30_000 });
  await settle(page);
  await shot("4-choose-route");

  await page.getByRole("button", { name: /^Choose .* route$/ }).click();
  await page.getByRole("button", { name: "Start" }).waitFor();
  await settle(page);
  await shot("5-preview");

  await page.getByRole("button", { name: "Start" }).click();
  await page.getByLabel("Trip summary").waitFor();
  await settle(page, 3000);
  await shot("6-navigation");

  if (size.isMobile) {
    await page.getByRole("button", { name: "Make the panel bigger" }).click();
    await settle(page, 800);
    await shot("7-turn-list");
  }

  if (WAIT_REROUTE > 0 && theme === "light") {
    console.log(`Waiting up to ${WAIT_REROUTE} s for a reroute banner. Close a road on this route from /official now.`);
    try {
      await page.getByRole("alert", { name: "Route warning" }).waitFor({ timeout: WAIT_REROUTE * 1000 });
      await settle(page, 1500);
      await shot("8-reroute");
    } catch {
      console.log("No road on this route was closed in time, so there is no reroute picture.");
    }
  }
  await context.close();
}

/** A close-up of map labels in central Kathmandu, to judge how Nepali names draw. */
async function labelCloseUp(browser) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true, geolocation: { latitude: 27.7076, longitude: 85.3108, accuracy: 15 }, permissions: ["geolocation"] });
  const page = await context.newPage();
  await page.goto(`${BASE}/route`, { waitUntil: "networkidle" });
  await settle(page, 4000);
  const map = page.getByTestId("ride-map");
  const box = await map.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  for (let i = 0; i < 4; i++) { await page.mouse.wheel(0, -300); await settle(page, 600); }
  await settle(page, 3000);
  const file = path.join(outDir, "phone-light-9-labels-closeup.png");
  await page.screenshot({ path: file, clip: { x: 20, y: 200, width: 350, height: 350 } });
  console.log("saved", path.relative(process.cwd(), file), "(check that Nepali names are joined correctly)");
  await context.close();
}

await mkdir(outDir, { recursive: true });
const browser = await chromium.launch();
try {
  for (const size of sizes) for (const theme of ["light", "dark"]) await run(browser, size, theme);
  await labelCloseUp(browser);
} finally {
  await browser.close();
}
console.log(`Done. Pictures are in ${path.relative(process.cwd(), outDir)}`);
