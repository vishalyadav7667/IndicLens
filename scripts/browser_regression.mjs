/**
 * Lightweight, reproducible headless browser regression & accessibility suite for IndicLens.
 *
 * Pinned reproducible test tooling (installed outside frontend/package.json):
 *   Windows PowerShell:
 *     npm --prefix "$env:TEMP\indic_e2e_tools" install --no-save playwright-core@1.66.1 axe-core@4.14.1
 *     $env:NODE_PATH="$env:TEMP\indic_e2e_tools\node_modules"; node scripts/browser_regression.mjs
 *
 *   Linux / macOS (install Chromium via `npx playwright-core@1.66.1 install chromium` if system Chrome/Chromium is absent):
 *     npm --prefix /tmp/indic_e2e_tools install --no-save playwright-core@1.66.1 axe-core@4.14.1
 *     NODE_PATH=/tmp/indic_e2e_tools/node_modules node scripts/browser_regression.mjs
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
let checksPassed = 0;
let assertionsCount = 0;

function recordAssertion(fn) {
  fn();
  assertionsCount += 1;
}

function recordPass(label) {
  checksPassed += 1;
  console.log(`PASS [${checksPassed}]: ${label}`);
}

function loadDep(name) {
  try {
    return require(name);
  } catch (err) {
    const nodePath = process.env.NODE_PATH;
    if (nodePath) {
      for (const base of nodePath.split(path.delimiter).filter(Boolean)) {
        const candidate = path.join(base, name);
        if (fs.existsSync(candidate)) {
          return require(candidate);
        }
      }
    }
    throw new Error(
      `Missing '${name}'. Install playwright-core and axe-core in a temporary directory and set NODE_PATH. Original error: ${err.message}`
    );
  }
}

const { chromium } = loadDep("playwright-core");
const axeSourcePath = require.resolve("axe-core/axe.min.js", {
  paths: (process.env.NODE_PATH || "")
    .split(path.delimiter)
    .filter(Boolean)
    .concat([process.cwd()]),
});

const APP_URL = (process.env.INDICLENS_URL || "http://127.0.0.1:3000").replace(/\/+$/, "");
const REPO_ROOT = process.cwd();

function resolveBrowserExecutable() {
  if (process.env.PLAYWRIGHT_EXECUTABLE_PATH && fs.existsSync(process.env.PLAYWRIGHT_EXECUTABLE_PATH)) {
    return process.env.PLAYWRIGHT_EXECUTABLE_PATH;
  }
  const candidates = [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return undefined;
}

async function runAxe(page, label) {
  await page.addScriptTag({ path: axeSourcePath });
  const results = await page.evaluate(async () => window.axe.run(document));
  recordAssertion(() =>
    assert.equal(
      results.violations.length,
      0,
      `[${label}] Expected 0 axe-core violations, got ${results.violations.length}: ${JSON.stringify(
        results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }))
      )}`
    )
  );
  recordPass(`axe-core audit (${label}) — 0 violations`);
}

async function uploadAndExtract(page, filePath, langCode, expectedSubstring) {
  const removeBtn = page.getByRole("button", { name: /^Remove /i });
  if (await removeBtn.count()) {
    await removeBtn.first().click();
  }
  await page.getByLabel("Choose document image file").setInputFiles(filePath);
  await page.locator("#source-language").selectOption(langCode);
  await page.getByRole("button", { name: /Extract Text/i }).click();
  const textarea = page.getByLabel("Original extracted text (editable before translation)");
  const deadline = Date.now() + 25_000;
  let text = "";
  while (Date.now() < deadline) {
    text = await textarea.inputValue();
    if (text.includes(expectedSubstring)) {
      assertionsCount += 1;
      return text;
    }
    await page.waitForTimeout(150);
  }
  assert.ok(text.includes(expectedSubstring), `Expected '${expectedSubstring}' in OCR output, got: ${text}`);
  assertionsCount += 1;
  return text;
}

async function main() {
  const executablePath = resolveBrowserExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  const consoleErrors = [];
  const pageErrors = [];
  let ignoreNetworkErrors = false;

  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      permissions: ["clipboard-read", "clipboard-write"],
      acceptDownloads: true,
    });
    const page = await context.newPage();

    page.on("console", (msg) => {
      if (msg.type() === "error" && !ignoreNetworkErrors) {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => {
      pageErrors.push(err.message);
    });

    await page.goto(APP_URL, { waitUntil: "networkidle" });
    await page.waitForSelector("#source-language option[value='en']", { state: "attached" });
    recordPass("Initial workspace loaded");

    // 1. Empty workspace axe-core audit + mobile viewport overflow check
    await runAxe(page, "empty-workspace");
    await page.setViewportSize({ width: 390, height: 844 });
    const mobileEmptyOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
    );
    recordAssertion(() =>
      assert.equal(mobileEmptyOverflow, false, "Mobile 390px empty workspace should not overflow")
    );
    await page.setViewportSize({ width: 1440, height: 900 });
    recordPass("Mobile 390px empty responsiveness check");

    // 2. English OCR
    const enPath = path.join(REPO_ROOT, "sample_images", "sample_notice_en.png");
    await uploadAndExtract(page, enPath, "en", "MUNICIPAL TRANSPORT NOTICE");
    recordPass("English upload & OCR");

    // 3. Source mismatch acknowledgment (target defaults to 'hi', so switch source to 'ta')
    await page.locator("#source-language").selectOption("ta");
    const translateBtn = page.getByRole("button", { name: /^Translate$/i });
    const disabledOnMismatch = await translateBtn.isDisabled();
    recordAssertion(() =>
      assert.equal(disabledOnMismatch, true, "Translate must be disabled on source mismatch")
    );
    await page.getByRole("checkbox", { name: /I confirm the text above matches/i }).check();
    const disabledAfterAck = await translateBtn.isDisabled();
    recordAssertion(() =>
      assert.equal(disabledAfterAck, false, "Translate enabled after mismatch confirmation")
    );
    recordPass("Source language mismatch acknowledgment");

    // 4. Hindi OCR
    const hiPath = path.join(REPO_ROOT, "sample_images", "sample_notice_hi.png");
    await uploadAndExtract(page, hiPath, "hi", "परिवहन");
    recordPass("Hindi upload & OCR");

    // 5. Same-language translation prevention
    await page.locator("#target-language").selectOption("hi");
    const disabledSameLang = await translateBtn.isDisabled();
    recordAssertion(() =>
      assert.equal(disabledSameLang, true, "Translate must be disabled when source === target")
    );
    await page.getByText("Select a different target language to translate.").waitFor();
    assertionsCount += 1;
    recordPass("Same-language translation prevention");

    // 6. Tamil OCR + Raw OCR toggle reset
    const taPath = path.join(REPO_ROOT, "sample_images", "sample_notice_ta.png");
    const taText = await uploadAndExtract(page, taPath, "ta", "நகராட்சி");
    recordAssertion(() =>
      assert.equal(taText.includes("\u200c"), false, "Normalized Tamil output must strip boundary ZWNJ")
    );
    const viewRawBtn = page.getByRole("button", { name: /View raw OCR/i });
    await viewRawBtn.waitFor();
    await viewRawBtn.click();
    await page.getByRole("button", { name: /Hide raw OCR/i }).waitFor();
    await page.getByRole("button", { name: /Extract Text/i }).click();
    await page.getByRole("button", { name: /View raw OCR/i }).waitFor({ timeout: 25000 });
    const hideCountAfterReset = await page.getByRole("button", { name: /Hide raw OCR/i }).count();
    recordAssertion(() => assert.equal(hideCountAfterReset, 0));
    recordPass("Tamil OCR normalization & raw toggle reset");

    // 7. Switch back to English, Mock translation, Copy, TXT download, populated mobile & axe-core checks
    await uploadAndExtract(page, enPath, "en", "MUNICIPAL TRANSPORT NOTICE");
    await page.locator("#target-language").selectOption("hi");
    await translateBtn.click();
    await page.getByText("DEMO / SIMULATED", { exact: true }).waitFor({ timeout: 15000 });
    const translatedBox = page.getByLabel("Translated output text");
    const translatedVal = await translatedBox.inputValue();
    recordAssertion(() =>
      assert.ok(translatedVal.includes("[DEMO / SIMULATED — NOT LIVE BHASHINI TRANSLATION]"))
    );
    recordPass("Mock translation with explicit simulation label");

    await page.getByRole("button", { name: "Copy original extracted text" }).click();
    const copiedOrig = await page.evaluate(() => navigator.clipboard.readText());
    recordAssertion(() => assert.ok(copiedOrig.includes("MUNICIPAL TRANSPORT NOTICE")));

    await page.getByRole("button", { name: "Copy translated text" }).click();
    const copiedTrans = await page.evaluate(() => navigator.clipboard.readText());
    recordAssertion(() => assert.ok(copiedTrans.includes("[DEMO / SIMULATED")));

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download TXT of translated text" }).click(),
    ]);
    recordAssertion(() =>
      assert.equal(download.suggestedFilename(), "indiclens-translation-hi.txt")
    );
    recordPass("Copy & Download TXT");

    await runAxe(page, "populated-workspace");
    await page.setViewportSize({ width: 390, height: 844 });
    const mobilePopulatedOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
    );
    recordAssertion(() =>
      assert.equal(mobilePopulatedOverflow, false, "Mobile 390px populated workspace should not overflow")
    );
    await page.setViewportSize({ width: 1440, height: 900 });
    recordPass("Mobile 390px populated responsiveness check");

    // 8. Manual text recovery after failed OCR
    const origTextarea = page.getByLabel("Original extracted text (editable before translation)");
    const sentinel = "MANUALLY EDITED SENTINEL LINE";
    await origTextarea.fill(sentinel);
    ignoreNetworkErrors = true;
    await page.route("**/api/ocr/extract", (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: { message: "Simulated OCR failure" } }),
      })
    );
    await page.getByRole("button", { name: /Extract Text/i }).click();
    await page.getByRole("button", { name: /Replace & Extract/i }).click();
    await page.getByText(/previous manually edited text was restored/i).waitFor({ timeout: 10000 });
    const restoredVal = await origTextarea.inputValue();
    recordAssertion(() =>
      assert.equal(restoredVal, sentinel, "Manual edits must be restored on failed OCR")
    );
    await page.unroute("**/api/ocr/extract");
    ignoreNetworkErrors = false;
    recordPass("Manual text recovery on failed OCR");

    // 9. Stale response prevention
    await page.route("**/api/translate", async (route) => {
      await new Promise((r) => setTimeout(r, 800));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "success",
          translated_text: "STALE_TRANSLATION_SHOULD_NOT_APPEAR",
          source_language: "en",
          target_language: "hi",
          source_language_name: "English",
          target_language_name: "Hindi",
          provider: "IndicLens Demo Simulator (Mock Mode)",
          mode: "mock",
          is_simulated: true,
          disclaimer: "Mock",
        }),
      });
    });
    await translateBtn.click();
    await page.getByRole("button", { name: /^Remove /i }).first().click();
    await page.waitForTimeout(1000);
    const staleVal = await translatedBox.inputValue();
    recordAssertion(() =>
      assert.equal(staleVal, "", "Stale translation response must not populate UI")
    );
    await page.unroute("**/api/translate");
    recordPass("Stale translation response prevention");

    // 10. Backend offline state
    ignoreNetworkErrors = true;
    await page.route("**/api/**", (route) => route.abort("connectionrefused"));
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByText("Backend Connection Error").waitFor({ timeout: 10000 });
    await page.getByRole("button", { name: /Retry Connection/i }).waitFor();
    assertionsCount += 2;
    recordPass("Backend offline error state");

    recordAssertion(() =>
      assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join("; ")}`)
    );
    recordAssertion(() =>
      assert.equal(pageErrors.length, 0, `Unexpected page errors: ${pageErrors.join("; ")}`)
    );
    recordPass("Zero unexpected console or page errors");
    console.log(`\nPASSED: ${checksPassed} checks (${assertionsCount} assertions).`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("BROWSER REGRESSION FAILED:", err);
  process.exit(1);
});
