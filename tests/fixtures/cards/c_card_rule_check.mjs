/* Level 3's card rule and labels (spec 03 §7.8 items 5 and 7; F-C1, F-C5,
 * F-C7, F-C9), drawn in real Chromium through the MCP Apps dialect.
 *
 * `--cases <file>` (written by ``tests/test_card_rule_l3.py``):
 *   {"<id>": {"card": "<card html path>", "width": 720, "result": {...}}}
 * Each case is one CallToolResult delivered as the host delivers it.
 *
 * Prints ONE JSON object on stdout: {"<id>": probe}. The probe carries the
 * card's visible text, its note lines, and, for a receipt row, each number's
 * name and value and whether the numbers are shown at that width, the
 * card's height (`modes`, optional, is the host's availableDisplayModes:
 * ["inline", "fullscreen"] draws Expand as a host that offers it does;
 * `display`, optional, the display mode the host opens the card in).
 *
 * Usage: node c_card_rule_check.mjs --cases <file>
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../../../../..");
const require = createRequire(
  path.join(repoRoot, "services/keel-app/package.json"),
);

function arg(name) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : null;
}
const casesFile = arg("cases");
if (!casesFile) {
  console.error("usage: c_card_rule_check.mjs --cases <file>");
  process.exit(2);
}
const cases = JSON.parse(fs.readFileSync(casesFile, "utf8"));
const esc = (v) => JSON.stringify(v).replace(/<\//g, "<\\/");

function mcpHarness(card, result, width, modes, display) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:0}.frame{width:${width}px}iframe{border:0;width:100%;display:block}
</style></head><body><div class="frame"><iframe id="c"></iframe></div>
<script>window.__CARD__=${esc(card)};window.__RESULT__=${esc(result)};
const f=document.getElementById("c");
function send(m){f.contentWindow.postMessage(m,"*");}
window.addEventListener("message",(ev)=>{const m=ev.data;if(!m||m.jsonrpc!=="2.0")return;
 if(m.method==="ui/initialize"){
   send({jsonrpc:"2.0",id:m.id,result:{protocolVersion:"2026-01-26",hostContext:{
     theme:"light",displayMode:${JSON.stringify(display)},availableDisplayModes:${JSON.stringify(modes)},styles:{variables:{}}}}});}
 else if(m.method==="ui/notifications/initialized"){
   send({jsonrpc:"2.0",method:"ui/notifications/tool-result",params:window.__RESULT__});}
 else if(m.method==="ui/notifications/size-changed"){f.style.height=m.params.height+"px";}
 else if(m.id!=null){send({jsonrpc:"2.0",id:m.id,result:{}});}});
f.srcdoc=window.__CARD__;
</script></body></html>`;
}

const PROBE = () => {
  const vis = (el) => {
    if (!el) return false;
    if (el.closest(".rr-dropped")) return false;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const txt = (el) => (el ? (el.textContent || "").trim() : "");
  const nums = document.querySelector(".rr-nums");
  const row = document.querySelector(".rr");
  return {
    text: (document.getElementById("root").innerText || "").trim(),
    notes: Array.from(document.querySelectorAll("#card-body .note")).map(txt),
    numLabels: Array.from(document.querySelectorAll(".rr-nums .rr-lab")).map(
      txt,
    ),
    numValues: Array.from(document.querySelectorAll(".rr-nums .rr-v")).map(txt),
    numsShown: vis(nums),
    labelsShown: Array.from(document.querySelectorAll(".rr-nums .rr-lab")).map(
      vis,
    ),
    rowOverflow: row ? row.scrollWidth - row.clientWidth : null,
    errLine: txt(document.querySelector(".err-line")),
    refusal: txt(document.querySelector(".st-refusal-w")),
    provenance: txt(document.querySelector(".rr-prov")),
    // L3E (F1): the card's whole height as the host sizes its frame, and
    // every link's visible words and title (F8).
    height: Math.round(document.documentElement.getBoundingClientRect().height),
    links: Array.from(document.querySelectorAll("a")).map((a) => ({
      text: txt(a),
      title: a.getAttribute("title"),
    })),
    // L3E (F3): whether a receipt row's own line is cut (an ellipsis or a
    // line clamp), and whether the row's actions sit on a line of their own.
    provClipped: (() => {
      const p = document.querySelector(".rr-prov");
      if (!p || !vis(p)) return null;
      return (
        p.scrollHeight > p.clientHeight + 1 || p.scrollWidth > p.clientWidth + 1
      );
    })(),
    // L3E (F4, F6): the card's own words about a refusal or a limit, the
    // rows a person reads instead of a result.
    words: Array.from(
      document.querySelectorAll(
        ".st-refusal-w, .st-issue-w, .st-issue-s, .err-line, .sc-err, .sc-limit, .plan-limit",
      ),
    )
      .filter(vis)
      .map(txt)
      .join(" | "),
    // L3E (F5): each labelled number stacks its name over its value.
    numsColumn: Array.from(document.querySelectorAll(".rr-nums .rr-num")).map(
      (n) => getComputedStyle(n).flexDirection === "column",
    ),
    actsOwnLine: (() => {
      const a = document.querySelector(".rr .rr-acts");
      return a ? !!a.closest("[data-acts-only]") : null;
    })(),
  };
};

const { chromium } = require("playwright");
const browser = await chromium.launch();
const out = {};
try {
  for (const [id, c] of Object.entries(cases)) {
    const card = fs.readFileSync(c.card, "utf8");
    const width = c.width || 720;
    const page = await browser.newPage({
      viewport: { width: width + 40, height: 900 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.setContent(
      mcpHarness(
        card,
        c.result,
        width,
        c.modes || ["inline"],
        c.display || "inline",
      ),
    );
    const frame = await (async () => {
      for (let i = 0; i < 50; i++) {
        const fr = page.frames().find((x) => x !== page.mainFrame());
        if (fr) return fr;
        await page.waitForTimeout(20);
      }
      return null;
    })();
    await frame.waitForFunction(
      () => !document.querySelector("#card-body[aria-busy='true'] .skeleton"),
      null,
      { timeout: 5000 },
    );
    await page.waitForTimeout(150);
    // L3E: `click`, optional, a selector the person taps before the probe
    // (a disclosure such as Show steps), so what it opens is measured too.
    if (c.click) {
      await frame.click(c.click);
      await page.waitForTimeout(150);
    }
    out[id] = { ...(await frame.evaluate(PROBE)), errors };
    await page.close();
  }
} finally {
  await browser.close();
}
process.stdout.write(JSON.stringify(out));
