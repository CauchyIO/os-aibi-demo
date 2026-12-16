/**
 * The thumbnail of each bank's app on the Databricks Apps page (CAU-2216): a 640×360 PNG under 250 KB
 * (what the Apps page asks for), the bank's official file unchanged and centred on its skin's
 * `--bank-band` colour, rendered in the installed Chrome through `playwright-core` (the client tooling's,
 * as `screenshots.mjs`). The file is the bank's square mark when its folder has one
 * (`public/brand/<bank>-mark.png`), else its logo (`<bank>-logo.svg`); it is scaled to fit 60 % of the
 * frame, never cropped or recoloured. `scripts/setup_acc_apps.py --apply` uploads the result.
 *
 *   node scripts/thumbnails.mjs [--only <bank>] [--out resources/thumbnails]
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// playwright-core is a dev dependency of the client tooling in src/, not of the repo root
const { chromium } = createRequire(new URL("../src/package.json", import.meta.url))("playwright-core");
const REPO = fileURLToPath(new URL("..", import.meta.url));
const APPS = join(REPO, "src", "apps");

const arg = (name, fallback) => {
  const i = process.argv.indexOf(name);
  return i === -1 ? fallback : process.argv[i + 1];
};
const only = arg("--only", null);
const out = resolve(REPO, arg("--out", "resources/thumbnails"));

const WIDTH = 640;
const HEIGHT = 360;
const MAX_BYTES = 250 * 1024;
const FILL = 0.6; // the share of the frame the file may take, each way

/** A PNG's width and height, from its IHDR chunk. */
function pngSize(bytes) {
  if (bytes.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") throw new Error("not a PNG");
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
}

/** An SVG's width and height, from its viewBox. */
function svgSize(text) {
  const box = /viewBox="([^"]+)"/.exec(text);
  if (!box) throw new Error("the SVG has no viewBox");
  const [, , width, height] = box[1]
    .trim()
    .split(/[\s,]+/)
    .map(Number);
  return { width, height };
}

/** The colour the skin gives `--bank-band` in the bank's own block. */
function band(skin, key) {
  const block = new RegExp(`html\\[data-bank="${key}"\\]\\s*\\{([^}]*)\\}`).exec(skin);
  const colour = block && /--bank-band:\s*(#[0-9a-fA-F]{3,8})\s*;/.exec(block[1]);
  if (!colour) throw new Error(`skin.css sets no --bank-band for ${key}`);
  return colour[1];
}

/** What a bank's thumbnail is made of: the file, its size and type, and the background. */
function plan(dir) {
  const { key } = JSON.parse(readFileSync(join(dir, "profile.json"), "utf-8"));
  const brand = join(dir, "ui", "public", "brand");
  const mark = join(brand, `${key}-mark.png`);
  const file = existsSync(mark) ? mark : join(brand, `${key}-logo.svg`);
  const bytes = readFileSync(file);
  const svg = file.endsWith(".svg");
  const size = svg ? svgSize(bytes.toString("utf-8")) : pngSize(bytes);
  const background = band(readFileSync(join(dir, "ui", "skin.css"), "utf-8"), key);
  return { key, file, bytes, type: svg ? "image/svg+xml" : "image/png", size, background };
}

async function render(browser, p) {
  const scale = Math.min((WIDTH * FILL) / p.size.width, (HEIGHT * FILL) / p.size.height);
  const [w, h] = [p.size.width * scale, p.size.height * scale];
  const src = `data:${p.type};base64,${p.bytes.toString("base64")}`;
  const page = await browser.newPage({ viewport: { width: WIDTH, height: HEIGHT }, deviceScaleFactor: 1 });
  await page.setContent(
    `<html><body style="margin:0;width:${WIDTH}px;height:${HEIGHT}px;background:${p.background};display:flex;align-items:center;justify-content:center">` +
      `<img src="${src}" alt="" style="display:block;width:${w}px;height:${h}px"></body></html>`,
  );
  await page.locator("img").evaluate((img) => img.decode());
  const target = join(out, `${p.key}.png`);
  await page.screenshot({ path: target, clip: { x: 0, y: 0, width: WIDTH, height: HEIGHT } });
  await page.close();
  return target;
}

mkdirSync(out, { recursive: true });
const dirs = readdirSync(APPS)
  .map((d) => join(APPS, d))
  .filter((d) => existsSync(join(d, "profile.json")))
  .sort();
const browser = await chromium.launch({ channel: "chrome", headless: true });
const problems = [];
try {
  for (const dir of dirs) {
    const p = plan(dir);
    if (only && only !== p.key) continue;
    const target = await render(browser, p);
    const { width, height } = pngSize(readFileSync(target));
    const bytes = statSync(target).size;
    console.log(`${p.key}: ${target.slice(REPO.length)} ${width}x${height}, ${bytes} bytes (${p.file.slice(REPO.length)} on ${p.background})`);
    if (width !== WIDTH || height !== HEIGHT) problems.push(`${p.key}: ${width}x${height}, not ${WIDTH}x${HEIGHT}`);
    if (bytes >= MAX_BYTES) problems.push(`${p.key}: ${bytes} bytes, not under ${MAX_BYTES}`);
  }
} finally {
  await browser.close();
}
if (problems.length) {
  console.error(problems.join("\n"));
  process.exit(1);
}
