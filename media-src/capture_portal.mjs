import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const BASE_URL = process.env.PORTAL_URL || "http://localhost:3000";
const EMAIL = process.env.DEMO_EMAIL || "rowan@maple.family";
const PASSWORD = process.env.DEMO_PASSWORD || "MapleDemo#2026";
const IMG_DIR = path.resolve("website/docs/img");
const WEBSITE_DIR = path.resolve("website");
const HOMEPAGE_ONLY = process.argv.includes("--homepage-only");
const CACHE_DIR = path.resolve(
  process.env.MEDIA_CACHE_DIR || path.join(os.tmpdir(), "sproutshield-media-cache")
);

fs.mkdirSync(IMG_DIR, { recursive: true });
fs.mkdirSync(CACHE_DIR, { recursive: true });

const HIDE_NEXT_DEV_CSS = `
  nextjs-portal,
  [data-nextjs-toast],
  [data-nextjs-dialog-overlay],
  #__next-build-watcher {
    display: none !important;
    visibility: hidden !important;
    opacity: 0 !important;
    pointer-events: none !important;
  }
`;

async function stripDevBadge(page) {
  await page.evaluate((css) => {
    if (!document.getElementById("__hide-next-dev")) {
      const style = document.createElement("style");
      style.id = "__hide-next-dev";
      style.textContent = css;
      document.head.appendChild(style);
    }
    document.querySelectorAll("nextjs-portal, [data-nextjs-toast]").forEach((el) => el.remove());
  }, HIDE_NEXT_DEV_CSS);
}

async function settle(page, extraMs = 450) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page
    .waitForFunction(
      () => {
        const text = document.body?.innerText || "";
        return !text.includes("Loading…") && !text.includes("Loading map…");
      },
      { timeout: 15000 }
    )
    .catch(() => {});
  await stripDevBadge(page);
  await page.waitForTimeout(extraMs);
  await stripDevBadge(page);
}

async function boxOf(locator) {
  const b = await locator.first().boundingBox();
  if (!b) return null;
  return {
    x: Math.round(b.x),
    y: Math.round(b.y),
    w: Math.round(b.width),
    h: Math.round(b.height),
    cx: Math.round(b.x + b.width / 2),
    cy: Math.round(b.y + b.height / 2),
  };
}

async function shot(page, outPath) {
  await stripDevBadge(page);
  await page.screenshot({ path: outPath, type: "png" });
}

function findChromiumExecutable() {
  if (process.env.CHROME_EXE && fs.existsSync(process.env.CHROME_EXE)) {
    return process.env.CHROME_EXE;
  }
  const base = path.join(process.env.LOCALAPPDATA || "", "ms-playwright");
  if (fs.existsSync(base)) {
    const dirs = fs.readdirSync(base).filter((d) => d.startsWith("chromium_headless_shell-") || d.startsWith("chromium-")).sort().reverse();
    for (const d of dirs) {
      const candidates = [
        path.join(base, d, "chrome-headless-shell-win64", "chrome-headless-shell.exe"),
        path.join(base, d, "chrome-win64", "chrome.exe"),
      ];
      for (const c of candidates) {
        if (fs.existsSync(c)) return c;
      }
    }
  }
  return undefined;
}

async function main() {
  const executablePath = findChromiumExecutable();
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const coords = {};

  // --- Desktop context (1280x800 @ 2x -> 2560x1600, crisp retina) ----------
  const context = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 2,
  });
  await context.addInitScript((css) => {
    const inject = () => {
      if (document.head && !document.getElementById("__hide-next-dev")) {
        const style = document.createElement("style");
        style.id = "__hide-next-dev";
        style.textContent = css;
        document.head.appendChild(style);
      }
      document.querySelectorAll("nextjs-portal, [data-nextjs-toast]").forEach((el) => el.remove());
    };
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", inject);
    } else {
      inject();
    }
  }, HIDE_NEXT_DEV_CSS);

  const page = await context.newPage();

  // Sign in
  await page.goto(`${BASE_URL}/login`, { waitUntil: "networkidle" });
  await page.fill('input[type="email"], input[name="email"]', EMAIL);
  await page.fill('input[type="password"], input[name="password"]', PASSWORD);
  await Promise.all([
    page.waitForURL("**/dashboard**", { timeout: 15000 }),
    page.click('button[type="submit"]'),
  ]);
  await settle(page, 600);

  // Save auth tokens for mobile & homepage contexts
  const authStorage = await page.evaluate(() => ({
    token: localStorage.getItem("sproutshield_token"),
    refresh: localStorage.getItem("sproutshield_refresh_token"),
    familyId: localStorage.getItem("sproutshield_family_id"),
  }));

  if (!HOMEPAGE_ONLY) {

  // 1. Home Dashboard
  await shot(page, path.join(IMG_DIR, "dashboard.png"));
  await shot(page, path.join(CACHE_DIR, "tour_home.png"));
  coords.home = {
    alertBanner: await boxOf(page.locator("main .card").first()),
    statsRow: await boxOf(page.locator("main .grid").first()),
    reviewBtn: await boxOf(page.getByRole("link", { name: /Review alerts|View alerts/i })),
  };

  // 2. Family Page
  await page.goto(`${BASE_URL}/dashboard/family`, { waitUntil: "networkidle" });
  await settle(page, 500);
  await shot(page, path.join(IMG_DIR, "family.png"));
  await shot(page, path.join(CACHE_DIR, "tour_family.png"));
  coords.family = {
    navLink: await boxOf(page.locator('header a[href="/dashboard/family"]')),
    membersCard: await boxOf(page.locator(".card", { hasText: "Protected members" })),
    profilesCard: await boxOf(page.locator(".card", { hasText: "Shared Web Profiles" })),
  };

  // 3. Devices Page + Quick Pair Modal
  await page.goto(`${BASE_URL}/dashboard/devices`, { waitUntil: "networkidle" });
  await settle(page, 500);
  await shot(page, path.join(IMG_DIR, "devices.png"));
  await shot(page, path.join(CACHE_DIR, "tour_devices.png"));
  coords.devices = {
    navLink: await boxOf(page.locator('header a[href="/dashboard/devices"]')),
    quickPairBtn: await boxOf(page.getByRole("button", { name: /Quick pair code/i })),
    table: await boxOf(page.locator(".devices-table")),
    phoneLink: await boxOf(page.locator('a', { hasText: "Family phone" })),
  };

  // Open Quick pair code modal, generate code for temporary device, capture, then remove it
  await page.getByRole("button", { name: /Quick pair code/i }).click();
  await page.fill("#deviceName", "Leo's tablet");
  await page.getByRole("button", { name: /Generate pairing code/i }).click();
  await page.waitForSelector(".pair-modal-card.has-code", { timeout: 10000 });
  await settle(page, 400);
  await shot(page, path.join(IMG_DIR, "pair-modal.png"));
  await shot(page, path.join(CACHE_DIR, "tour_pair_modal.png"));
  coords.pairModal = {
    modal: await boxOf(page.locator(".pair-modal-card")),
    doneBtn: await boxOf(page.getByRole("button", { name: "Done" })),
  };
  await page.getByRole("button", { name: "Done" }).click();
  await settle(page, 300);

  // Delete temporary "Leo's tablet"
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Actions for Leo's tablet" }).click();
  await page.getByRole("menuitem", { name: "Remove device" }).click();
  await settle(page, 500);

  // 4. Device Safety Rules (all tabs)
  await page.locator('a', { hasText: "Family phone" }).first().click();
  await page.waitForURL("**/policy**", { timeout: 15000 });
  await settle(page, 500);

  // Web Safety tab
  await shot(page, path.join(IMG_DIR, "device-policy.png"));
  await shot(page, path.join(CACHE_DIR, "tour_policy_web.png"));
  coords.policyWeb = {
    tab: await boxOf(page.getByRole("tab", { name: /Web Safety/i })),
    card: await boxOf(page.locator(".card", { hasText: "Website & Search Protection" })),
  };

  // Screen Time tab
  await page.getByRole("tab", { name: /Screen Time/i }).click();
  await settle(page, 350);
  await shot(page, path.join(IMG_DIR, "device-policy-screentime.png"));
  await shot(page, path.join(CACHE_DIR, "tour_policy_screentime.png"));
  coords.policyScreenTime = {
    tab: await boxOf(page.getByRole("tab", { name: /Screen Time/i })),
    pauseCard: await boxOf(page.locator(".card", { hasText: /Internet/i }).first()),
  };

  // Apps tab + App Blocking Scenario frames
  await page.getByRole("tab", { name: /Apps/i }).click();
  await settle(page, 350);
  await shot(page, path.join(IMG_DIR, "device-policy-apps.png"));
  await shot(page, path.join(CACHE_DIR, "tour_policy_apps.png"));
  await shot(page, path.join(CACHE_DIR, "app_step1.png"));
  coords.policyApps = {
    tab: await boxOf(page.getByRole("tab", { name: /Apps/i })),
    tiktokBtn: await boxOf(page.getByRole("button", { name: "TikTok", exact: true })),
  };

  await page.getByRole("button", { name: "TikTok", exact: true }).click();
  await settle(page, 300);
  await shot(page, path.join(CACHE_DIR, "app_step2.png"));
  coords.appStep2 = {
    saveBtn: await boxOf(page.getByRole("button", { name: /Save changes/i })),
    listItem: await boxOf(page.locator("ul.list li", { hasText: /TikTok/i })),
  };

  await page.getByRole("button", { name: /Save changes/i }).click();
  await page.waitForSelector(".success", { timeout: 10000 });
  await settle(page, 350);
  await shot(page, path.join(CACHE_DIR, "app_step3.png"));
  coords.appStep3 = {
    savedBanner: await boxOf(page.locator(".success")),
    listItem: await boxOf(page.locator("ul.list li", { hasText: /TikTok/i })),
  };

  // Revert TikTok rule so demo stays clean
  await page.locator("ul.list li", { hasText: /TikTok/i }).getByRole("button", { name: /Remove/i }).click();
  await page.getByRole("button", { name: /Save changes/i }).click();
  await settle(page, 300);

  // Scam & Risk Shield tab
  await page.getByRole("tab", { name: /Scam & Risk Shield/i }).click();
  await settle(page, 350);
  const sensSummary = page.locator("summary", { hasText: /Sensitivity/i });
  if (await sensSummary.count()) {
    await sensSummary.click();
    await settle(page, 300);
  }
  await shot(page, path.join(IMG_DIR, "device-policy-risk.png"));
  await shot(page, path.join(CACHE_DIR, "tour_policy_risk.png"));
  coords.policyRisk = {
    tab: await boxOf(page.getByRole("tab", { name: /Scam & Risk Shield/i })),
    card: await boxOf(page.locator(".card", { hasText: "Scam & Risk Shield" })),
  };

  // 5. Screen Time & Usage Page
  await page.goto(`${BASE_URL}/dashboard/usage`, { waitUntil: "networkidle" });
  await page.waitForSelector(".recharts-surface", { timeout: 10000 }).catch(() => {});
  await settle(page, 600);
  await shot(page, path.join(IMG_DIR, "usage.png"));
  await shot(page, path.join(CACHE_DIR, "tour_usage.png"));
  coords.usage = {
    navLink: await boxOf(page.locator('header a[href="/dashboard/usage"]')),
    summaryGrid: await boxOf(page.locator("main .grid").first()),
    chartCard: await boxOf(page.locator(".card", { hasText: "Time by app" })),
  };

  // 6. Alerts Queue & Alert Details + Alerts Scenario frames
  await page.goto(`${BASE_URL}/dashboard/alerts`, { waitUntil: "networkidle" });
  await settle(page, 500);
  await shot(page, path.join(IMG_DIR, "alerts.png"));
  await shot(page, path.join(CACHE_DIR, "tour_alerts.png"));
  await shot(page, path.join(CACHE_DIR, "alerts_step1.png"));
  const firstAlert = page.locator("ul.list li").first();
  coords.alerts = {
    navLink: await boxOf(page.locator('header a[href="/dashboard/alerts"]')),
    firstAlert: await boxOf(firstAlert),
    pushCard: await boxOf(page.locator(".card", { hasText: "Instant Push Alerts" })),
  };

  await firstAlert.click();
  await page.waitForSelector('[role="dialog"]', { timeout: 10000 });
  await settle(page, 400);
  await shot(page, path.join(IMG_DIR, "alert-detail.png"));
  await shot(page, path.join(CACHE_DIR, "tour_alert_detail.png"));
  await shot(page, path.join(CACHE_DIR, "alerts_step2.png"));
  coords.alertDetail = {
    drawer: await boxOf(page.locator('[role="dialog"] .card')),
    markReviewedBtn: await boxOf(page.getByRole("button", { name: /Mark as reviewed/i })),
    blockAppBtn: await boxOf(page.getByRole("button", { name: /Block app/i })),
  };

  // Click Mark as reviewed for Scenario step 3 (drawer closes & queue updates)
  await page.getByRole("button", { name: /Mark as reviewed/i }).click();
  await page.waitForSelector('[role="dialog"]', { state: "detached", timeout: 10000 }).catch(() => {});
  await settle(page, 450);
  await shot(page, path.join(CACHE_DIR, "alerts_step3.png"));
  coords.alertsStep3 = {
    queueCard: await boxOf(page.locator(".card").last()),
  };

  // 7. Location & Saved Places + Geofence Scenario frames
  await page.goto(`${BASE_URL}/dashboard/location`, { waitUntil: "networkidle" });
  await page
    .waitForFunction(() => document.querySelectorAll(".leaflet-tile-loaded").length >= 4, { timeout: 15000 })
    .catch(() => {});
  await settle(page, 1000);
  const savedPlacesTab = page.getByRole("button", { name: /Saved Places/i });
  if (await savedPlacesTab.count()) {
    await savedPlacesTab.click();
    await settle(page, 450);
  }
  const existingPractice = page.locator('button[aria-label="Delete Practice"]');
  if (await existingPractice.count()) {
    page.once("dialog", (d) => d.accept());
    await existingPractice.click();
    await settle(page, 400);
  }
  await shot(page, path.join(IMG_DIR, "location.png"));
  await shot(page, path.join(CACHE_DIR, "tour_location.png"));
  await shot(page, path.join(CACHE_DIR, "geo_step1.png"));
  coords.location = {
    navLink: await boxOf(page.locator('header a[href="/dashboard/location"]')),
    addPlaceBtn: await boxOf(page.getByRole("button", { name: /Add Place/i }).first()),
    mapContainer: await boxOf(page.locator(".leaflet-container")),
  };

  // Geofence Scenario step 2: Open Add Saved Place, pick "Practice" preset, set coords & 250m radius
  await page.getByRole("button", { name: /Add Place/i }).first().click();
  await settle(page, 350);
  const practiceBtn = page.getByRole("button", { name: "Practice", exact: true });
  if (await practiceBtn.count()) {
    await practiceBtn.click();
  } else {
    await page.fill('input[placeholder*="Home"]', "Practice");
  }
  const radius250 = page.getByRole("button", { name: "250m", exact: true });
  if (await radius250.count()) {
    await radius250.click();
  }
  // Click on an empty area of the Leaflet map to place the pin cleanly
  const mapBox = await page.locator(".leaflet-container").boundingBox();
  if (mapBox) {
    await page.mouse.click(mapBox.x + mapBox.width * 0.78, mapBox.y + mapBox.height * 0.25);
    await settle(page, 400);
  }
  await shot(page, path.join(CACHE_DIR, "geo_step2.png"));
  const savePlaceBtn = page.getByRole("button", { name: /Save Place/i }).last();
  coords.geoStep2 = {
    saveBtn: await boxOf(savePlaceBtn),
  };

  await savePlaceBtn.click();
  await settle(page, 600);
  await shot(page, path.join(CACHE_DIR, "geo_step3.png"));
  coords.geoStep3 = {
    practiceCard: await boxOf(page.locator('[role="button"]', { hasText: "Practice" })),
  };

  // Clean up temporary "Practice" place
  const deletePractice = page.locator('button[aria-label="Delete Practice"]');
  if (await deletePractice.count()) {
    page.once("dialog", (d) => d.accept());
    await deletePractice.click();
    await settle(page, 400);
  }

  fs.writeFileSync(path.join(CACHE_DIR, "coords.json"), JSON.stringify(coords, null, 2));
  await context.close();

  // --- Mobile context (390x844 @ 2x -> 780x1688) ----------------------------
  const mobile = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
  });
  await mobile.addInitScript(
    ({ css, auth }) => {
      if (auth.token) localStorage.setItem("sproutshield_token", auth.token);
      if (auth.refresh) localStorage.setItem("sproutshield_refresh_token", auth.refresh);
      if (auth.familyId) localStorage.setItem("sproutshield_family_id", auth.familyId);
      const inject = () => {
        if (document.head && !document.getElementById("__hide-next-dev")) {
          const style = document.createElement("style");
          style.id = "__hide-next-dev";
          style.textContent = css;
          document.head.appendChild(style);
        }
        document.querySelectorAll("nextjs-portal, [data-nextjs-toast]").forEach((el) => el.remove());
      };
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", inject);
      } else {
        inject();
      }
    },
    { css: HIDE_NEXT_DEV_CSS, auth: authStorage }
  );

  const mPage = await mobile.newPage();

  await mPage.goto(`${BASE_URL}/dashboard`, { waitUntil: "networkidle" });
  await settle(mPage, 500);
  await shot(mPage, path.join(IMG_DIR, "m-dashboard.png"));

  await mPage.goto(`${BASE_URL}/dashboard/devices`, { waitUntil: "networkidle" });
  await settle(mPage, 500);
  await shot(mPage, path.join(IMG_DIR, "m-devices.png"));

  await mPage.goto(`${BASE_URL}/dashboard/alerts`, { waitUntil: "networkidle" });
  await settle(mPage, 500);
  await shot(mPage, path.join(IMG_DIR, "m-alerts.png"));

  // Open mobile nav menu
  const menuBtn = mPage.locator('header button[aria-label*="menu" i], header button:has(svg)').last();
  await menuBtn.click();
  await settle(mPage, 300);
  await shot(mPage, path.join(IMG_DIR, "m-nav.png"));

  await mobile.close();
  } // end !HOMEPAGE_ONLY

  // --- Homepage tour-picker context (1200px wide, full content height @ 2x) ---
  const hpContext = await browser.newContext({
    viewport: { width: 1200, height: 900 },
    deviceScaleFactor: 2,
  });
  await hpContext.addInitScript(
    ({ css, auth }) => {
      if (auth.token) localStorage.setItem("sproutshield_token", auth.token);
      if (auth.refresh) localStorage.setItem("sproutshield_refresh_token", auth.refresh);
      if (auth.familyId) localStorage.setItem("sproutshield_family_id", auth.familyId);
      const inject = () => {
        if (document.head && !document.getElementById("__hide-next-dev")) {
          const style = document.createElement("style");
          style.id = "__hide-next-dev";
          style.textContent = css;
          document.head.appendChild(style);
        }
        document.querySelectorAll("nextjs-portal, [data-nextjs-toast]").forEach((el) => el.remove());
      };
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", inject);
      } else {
        inject();
      }
    },
    { css: HIDE_NEXT_DEV_CSS, auth: authStorage }
  );

  const hpPage = await hpContext.newPage();
  const hpTargets = [
    { route: "/dashboard", file: "dashboard-preview.png" },
    { route: "/dashboard/family", file: "dashboard-family.png" },
    { route: "/dashboard/devices", file: "dashboard-devices.png" },
    { route: "/dashboard/usage", file: "dashboard-usage.png", waitSelector: ".recharts-surface" },
    { route: "/dashboard/alerts", file: "dashboard-alerts.png" },
    { route: "/dashboard/location", file: "dashboard-location.png", isLocation: true },
  ];

  for (const t of hpTargets) {
    await hpPage.setViewportSize({ width: 1200, height: 900 });
    await hpPage.goto(`${BASE_URL}${t.route}`, { waitUntil: "networkidle" });
    if (t.waitSelector) {
      await hpPage.waitForSelector(t.waitSelector, { timeout: 10000 }).catch(() => {});
    }
    if (t.isLocation) {
      await hpPage
        .waitForFunction(() => document.querySelectorAll(".leaflet-tile-loaded").length >= 4, { timeout: 15000 })
        .catch(() => {});
      await settle(hpPage, 900);
      const savedPlacesTab = hpPage.getByRole("button", { name: /Saved Places/i });
      if (await savedPlacesTab.count()) {
        await savedPlacesTab.click();
        await settle(hpPage, 400);
      }
    } else {
      await settle(hpPage, 500);
    }

    const contentHeight = await hpPage.evaluate(() => {
      const containers = Array.from(document.querySelectorAll("main, body > div > .container, .container"));
      let maxBottom = 720;
      for (const el of containers) {
        const rect = el.getBoundingClientRect();
        if (rect.height > 100) {
          maxBottom = Math.max(maxBottom, rect.bottom + window.scrollY);
        }
      }
      return Math.min(1800, Math.ceil(maxBottom) + 32);
    });
    await hpPage.setViewportSize({ width: 1200, height: contentHeight });
    await settle(hpPage, 250);
    await shot(hpPage, path.join(WEBSITE_DIR, t.file));
    console.log(`HOMEPAGE_SHOT ${t.file}: 1200x${contentHeight}`);
  }

  await hpContext.close();
  await browser.close();
  console.log("Captured all desktop, mobile, and scenario frames cleanly.");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
