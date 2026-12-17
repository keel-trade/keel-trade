/* Host walk 2026-12-17, D8 and D11 (Q-10715, Q-10716).
 *
 * D8: a compare of three runs of one saved version read "v1" in every
 * column and legend entry. D11: a run strip's name was cut mid-word
 * ("Top-20 ro…/short)"). This renders each arm's envelope in the card it
 * names (the full or the listed twin, through the MCP Apps bridge) at the
 * arm's width and reads what is SHOWN: the receipt row's name, the compare
 * card's column heads (own text, without the baseline badge), their titles,
 * the legend and the narrow blocks' leads.
 *
 * Prints ONE JSON object {arm: measurement} on stdout;
 * ``tests/test_cards_walk1217_compare.py`` makes the assertions.
 *
 * Usage: node c_walk1217_compare_check.mjs --cards <dir of {card}.html>
 *          --arms <file: [{arm, card, width, env}]>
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

function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : fallback;
}

const cardsDir = arg("cards");
const armsFile = arg("arms");
if (!cardsDir || !armsFile) {
  console.error(
    "usage: c_walk1217_compare_check.mjs --cards <dir> --arms <file>",
  );
  process.exit(2);
}
const arms = JSON.parse(fs.readFileSync(armsFile, "utf8"));
const cardHtml = (card) =>
  fs.readFileSync(path.join(cardsDir, `${card}.html`), "utf8");

function harness(card, envelope) {
  const inject =
    "window.__CARD__=" +
    JSON.stringify(card).replace(/<\//g, "<\\/") +
    ";window.__ENV__=" +
    JSON.stringify(envelope).replace(/<\//g, "<\\/") +
    ";";
  return `<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:0}.frame{width:var(--w)}iframe{border:0;width:100%;display:block}
</style></head><body><div class="frame"><iframe id="c"></iframe></div>
<script>${inject}
const f=document.getElementById("c");
function send(m){f.contentWindow.postMessage(m,"*");}
window.addEventListener("message",(ev)=>{const m=ev.data;if(!m||m.jsonrpc!=="2.0")return;
 if(m.method==="ui/initialize"){
   send({jsonrpc:"2.0",id:m.id,result:{protocolVersion:"2026-01-26",hostContext:{
     theme:"dark",displayMode:"inline",availableDisplayModes:["inline"],styles:{variables:{}}}}});}
 else if(m.method==="ui/notifications/initialized"){
   send({jsonrpc:"2.0",method:"ui/notifications/tool-result",
     params:{content:[{type:"text",text:JSON.stringify(window.__ENV__)}]}});}
 else if(m.method==="ui/notifications/size-changed"){
   f.style.height=m.params.height+"px";}});
f.srcdoc=window.__CARD__;
</script></body></html>`;
}

const PROBE = () => {
  const txt = (el) => ((el && el.innerText) || "").trim();
  const vis = (el) => {
    if (!el) return false;
    const cs = getComputedStyle(el);
    return cs.display !== "none" && el.getBoundingClientRect().width > 0;
  };
  const q = (s) => Array.from(document.querySelectorAll(s)).filter(vis);
  const own = (el) =>
    Array.from(el.childNodes)
      .filter((n) => n.nodeType === 3)
      .map((n) => n.textContent)
      .join("")
      .trim();
  const n = document.querySelector(".rr .rr-name");
  return {
    rrName: n
      ? {
          shown: n.textContent,
          full: n.getAttribute("data-full") || n.textContent,
          title: n.title,
          clipped: n.scrollWidth > n.clientWidth + 1,
          width: Math.round(n.getBoundingClientRect().width),
        }
      : null,
    columns: q("table.cmp th.run").map(own),
    titles: q("table.cmp th.run").map((el) => el.title),
    legend: q(".legend > span:not(.rest)").map(txt),
    leads: q(".row-item .lead").map(own),
  };
};

const { chromium } = require("playwright");
const browser = await chromium.launch();

async function measure(card, envelope, width) {
  const page = await browser.newPage({
    viewport: { width: width + 48, height: 1400 },
  });
  await page.setContent(harness(cardHtml(card), envelope));
  await page.addStyleTag({
    content: `.frame{--w:${width}px;width:${width}px}`,
  });
  await page.waitForTimeout(600);
  const frame = page.frames().find((fr) => fr !== page.mainFrame());
  const m = await frame.evaluate(PROBE);
  await page.close();
  return m;
}

const out = {};
for (const a of arms) out[a.arm] = await measure(a.card, a.env, a.width);
console.log(JSON.stringify(out, null, 1));
await browser.close();
