/* Q-10061: draw the deploy-preflight card in jsdom (no browser) and print what it shows.
 *
 * usage: node c_preflight_basis_check.mjs <jsdom module dir> <card html file> <envelope json file>
 *
 * The card is the page in ChatGPT's dialect (`window.openai.toolOutput` is the envelope), the way
 * `c_card_phone_check.mjs` feeds it, so the host adapter renders on load with no message round-trip. Prints one JSON
 * object: `{rows: [[label, value], ...], tiles: [text, ...], text}` (the kv table, the tiles and the whole visible
 * body text). jsdom has no layout; the card's resize and theme hooks get inert stand-ins.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const [jsdomDir, cardFile, envFile] = process.argv.slice(2);
const require = createRequire(path.join(jsdomDir, "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");

const card = readFileSync(cardFile, "utf8");
const env = readFileSync(envFile, "utf8");
const shim =
  "<script>window.openai={theme:'light',displayMode:'inline',maxHeight:900," +
  "callTool:function(){return Promise.resolve({})},openExternal:function(){}," +
  "sendFollowUpMessage:function(){},requestDisplayMode:function(){return Promise.resolve({mode:'inline'})}," +
  "notifyIntrinsicHeight:function(){},toolInput:{},toolOutput:" +
  env.replace(/</g, "\\u003c") +
  ",toolResponseMetadata:{}};" +
  "window.ResizeObserver=window.ResizeObserver||function(){return{observe:function(){},disconnect:function(){}}};" +
  "window.matchMedia=window.matchMedia||function(){return{matches:false,addEventListener:function(){},removeEventListener:function(){},addListener:function(){},removeListener:function(){}}};" +
  "</script>";
const html = card.replace(/<body([^>]*)>/, (_m, a) => `<body${a}>${shim}`);

const errors = [];
const virtualConsole = new VirtualConsole();
virtualConsole.on("jsdomError", (e) =>
  errors.push(String(e && e.message ? e.message : e)),
);
const dom = new JSDOM(html, {
  runScripts: "dangerously",
  pretendToBeVisual: true,
  virtualConsole,
});
await new Promise((r) => setTimeout(r, 300));
const doc = dom.window.document;
const body = doc.getElementById("card-body") || doc.body;
const rows = [...body.querySelectorAll("tr")].map((tr) =>
  [...tr.querySelectorAll("th,td")].map((c) => c.textContent.trim()),
);
const tiles = [...body.querySelectorAll(".tile, [class*='tile']")].map((t) =>
  t.textContent.trim(),
);
process.stdout.write(
  JSON.stringify({
    rows,
    tiles,
    text: body.textContent.replace(/\s+/g, " ").trim(),
    errors,
  }),
);
dom.window.close();
