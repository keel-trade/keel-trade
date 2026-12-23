/* R8C item 1: every card at phone widths (320 to 430 px), both themes, both host dialects, in real Chromium.
 *
 * Founder (2026-12-16, QD-111): "skip the phone, you just have render cards on diff phone sizes and make sure works
 * ok". `--cases <file>` (written by ``tests/test_card_phone_sizes_r8c.py`` or the stills run):
 *   {"<id>": {"card": "<card html path>", "width": 320, "theme": "light"|"dark", "host": "claude"|"chatgpt",
 *             "result": {...}, "modes": [...], "click": "<selector, optional>",
 *             "shot": "<png or jpg path, optional>"}}
 * Each case is one CallToolResult as the host delivers it: Claude's MCP Apps handshake in an iframe `width` px wide,
 * or ChatGPT's `window.openai` globals with the card as the page, `width` px wide.
 *
 * Prints ONE JSON object on stdout, {"<id>": probe}. The probe names, by a short element path, every phone failure
 * the founder listed: the page scrolls sideways (`hscroll`), an element drawn past the card's edge (`outside`), text
 * cut without an ellipsis (`cut`), a line clamped short (`clamped`), two runs of text drawn over each other
 * (`overlap`, HTML; `svgOverlap`, chart text), a control under 44 px tall (`smallTaps`); and, reported for the type
 * and contrast rules, text under 12 px (`tinyText`) and text under WCAG AA against what it is drawn on (`lowContrast`).
 * Ellipsis truncation is listed apart (`ellipsis`): a name shortened with "…" keeps its whole text in `title`. A
 * wordmark with nothing beside it on its line is `brandAlone` (Q-10931, Q-10932).
 *
 * Usage: node c_card_phone_check.mjs --cases <file>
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
  console.error("usage: c_card_phone_check.mjs --cases <file>");
  process.exit(2);
}
const cases = JSON.parse(fs.readFileSync(casesFile, "utf8"));
const esc = (v) => JSON.stringify(v).replace(/<\//g, "<\\/");

/* The conversation's own background under the card (the card itself is transparent): Claude's light and dark page,
 * ChatGPT's. Contrast is measured against what the person sees behind the text. */
const PAGE_BG = {
  claude: { light: "#faf9f5", dark: "#262624" },
  chatgpt: { light: "#ffffff", dark: "#212121" },
};

function claudePage(card, result, width, theme, modes) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:0;background:${PAGE_BG.claude[theme]}}.frame{width:${width}px}
iframe{border:0;width:100%;display:block}</style></head><body><div class="frame"><iframe id="c"></iframe></div>
<script>window.__CARD__=${esc(card)};window.__RESULT__=${esc(result)};
const f=document.getElementById("c");function send(m){f.contentWindow.postMessage(m,"*");}
window.addEventListener("message",(ev)=>{const m=ev.data;if(!m||m.jsonrpc!=="2.0")return;
 if(m.method==="ui/initialize"){send({jsonrpc:"2.0",id:m.id,result:{protocolVersion:"2026-01-26",hostContext:{
   theme:"${theme}",displayMode:"inline",availableDisplayModes:${JSON.stringify(modes)},styles:{variables:{}}}}});}
 else if(m.method==="ui/notifications/initialized"){
   send({jsonrpc:"2.0",method:"ui/notifications/tool-result",params:window.__RESULT__});}
 else if(m.method==="ui/notifications/size-changed"){f.style.height=m.params.height+"px";}
 else if(m.id!=null){send({jsonrpc:"2.0",id:m.id,result:{}});}});
f.srcdoc=window.__CARD__;</script></body></html>`;
}

/* ChatGPT: the card is the page; structuredContent is `toolOutput`, `_meta` is `toolResponseMetadata`. */
function chatgptPage(card, result, theme) {
  const shim =
    `<script>window.openai={theme:'${theme}',displayMode:'inline',maxHeight:900,` +
    "callTool:function(){return Promise.resolve({})},openExternal:function(){}," +
    "sendFollowUpMessage:function(){},requestDisplayMode:function(){return Promise.resolve({mode:'inline'})}," +
    "notifyIntrinsicHeight:function(){},toolInput:{},toolOutput:" +
    esc(result.structuredContent || {}) +
    ",toolResponseMetadata:" +
    esc(result._meta || {}) +
    `};</script><style>html{background:${PAGE_BG.chatgpt[theme]}}</style>`;
  return card.replace(/<body([^>]*)>/, (_m, a) => `<body${a}>${shim}`);
}

const PROBE = (pageBg) => {
  const root = document.getElementById("root") || document.body;
  const rr = root.getBoundingClientRect();
  const doc = document.documentElement;
  const vis = (el) => {
    if (!el || !el.isConnected) return false;
    if (el.closest(".rr-dropped,.sr-only,[hidden]")) return false;
    const cs = getComputedStyle(el);
    if (
      cs.display === "none" ||
      cs.visibility === "hidden" ||
      +cs.opacity === 0
    )
      return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };
  const name = (el) => {
    const parts = [];
    for (let e = el; e && e !== root && parts.length < 3; e = e.parentElement) {
      const cls =
        typeof e.className === "string"
          ? e.className.trim().split(/\s+/).filter(Boolean)[0]
          : "";
      parts.unshift(e.tagName.toLowerCase() + (cls ? "." + cls : ""));
    }
    return parts.join(">");
  };
  const short = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 48);
  const ownText = (el) =>
    Array.from(el.childNodes)
      .filter((n) => n.nodeType === 3 && n.textContent.trim())
      .map((n) => n.textContent)
      .join(" ")
      .trim();
  // Clipping ancestors: an element is visible only inside every ancestor that hides its overflow.
  const clipOf = (el) => {
    let box = { l: -1e9, r: 1e9, t: -1e9, b: 1e9 };
    for (
      let e = el.parentElement;
      e && e !== document.body;
      e = e.parentElement
    ) {
      const cs = getComputedStyle(e);
      if (/(hidden|clip|auto|scroll)/.test(cs.overflowX + cs.overflowY)) {
        const r = e.getBoundingClientRect();
        box = {
          l: Math.max(box.l, r.left),
          r: Math.min(box.r, r.right),
          t: Math.max(box.t, r.top),
          b: Math.min(box.b, r.bottom),
        };
      }
    }
    return box;
  };

  const out = {
    width: Math.round(rr.width),
    height: Math.round(doc.getBoundingClientRect().height),
    text: (root.innerText || "").trim(),
    hscroll: Math.max(
      doc.scrollWidth - doc.clientWidth,
      document.body.scrollWidth - document.body.clientWidth,
    ),
    outside: [],
    cut: [],
    ellipsis: [],
    clamped: [],
    nestedScroll: [],
    overlap: [],
    svgOverlap: [],
    smallTaps: [],
    tinyText: [],
    lowContrast: [],
  };
  const all = Array.from(root.querySelectorAll("*"));
  const leaves = [];
  for (const el of all) {
    const inSvg = el.closest("svg");
    if (inSvg && el.tagName.toLowerCase() !== "svg") continue;
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const clip = clipOf(el);
    // Drawn past the card's edge, and not hidden by a clipping ancestor (a clipped one is `cut` below).
    if (
      (r.right > rr.right + 1 || r.left < rr.left - 1) &&
      clip.r >= rr.right - 1 &&
      clip.l <= rr.left + 1
    ) {
      out.outside.push({
        el: name(el),
        text: short(el.innerText),
        right: Math.round(r.right - rr.right),
      });
    }
    if (
      /(hidden|clip)/.test(cs.overflowX) &&
      el.scrollWidth > el.clientWidth + 1
    ) {
      const rec = {
        el: name(el),
        text: short(el.innerText),
        over: el.scrollWidth - el.clientWidth,
      };
      (cs.textOverflow === "ellipsis" ? out.ellipsis : out.cut).push(rec);
    }
    if (
      /(hidden|clip)/.test(cs.overflowY) &&
      el.scrollHeight > el.clientHeight + 1 &&
      cs.webkitLineClamp !== "none"
    ) {
      out.clamped.push({ el: name(el), text: short(el.innerText) });
    }
    if (
      /(auto|scroll)/.test(cs.overflowX) &&
      el.scrollWidth > el.clientWidth + 1
    ) {
      out.nestedScroll.push({
        el: name(el),
        over: el.scrollWidth - el.clientWidth,
      });
    }
    const interactive =
      el.matches(
        "a[href],button,[role=button],[role=tab],summary,input,select,[tabindex]:not([tabindex='-1'])",
      ) && !el.disabled;
    if (interactive && r.height < 44) {
      out.smallTaps.push({
        el: name(el),
        text: short(el.innerText || el.getAttribute("aria-label")),
        h: Math.round(r.height),
      });
    }
    const own = ownText(el);
    if (own) leaves.push({ el, own, r, cs });
  }

  // Text runs over each other: each text node's own box (a Range), not the element's padding, cut to what its
  // clipping boxes let through (a Range reports an ellipsised run at its whole, unclipped width).
  const runs = [];
  for (const { el, own, cs } of leaves) {
    const fs = parseFloat(cs.fontSize);
    if (fs < 12) out.tinyText.push({ el: name(el), text: short(own), px: fs });
    let box = clipOf(el);
    if (/(hidden|clip)/.test(cs.overflowX + cs.overflowY)) {
      const r = el.getBoundingClientRect();
      box = {
        l: Math.max(box.l, r.left),
        r: Math.min(box.r, r.right),
        t: Math.max(box.t, r.top),
        b: Math.min(box.b, r.bottom),
      };
    }
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      for (const q of range.getClientRects()) {
        const b = {
          left: Math.max(q.left, box.l),
          right: Math.min(q.right, box.r),
          top: Math.max(q.top, box.t),
          bottom: Math.min(q.bottom, box.b),
        };
        if (b.right - b.left > 1 && b.bottom - b.top > 1) runs.push({ el, b });
      }
    }
    // Contrast against the first opaque background under the text (the host page under a transparent card).
    const rgba = (s) => (s.match(/[\d.]+/g) || []).map(Number);
    const lum = ([r, g, b]) => {
      const f = (c) =>
        (c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    let bg = rgba(pageBg);
    const stack = [];
    for (let e = el; e; e = e.parentElement)
      stack.push(getComputedStyle(e).backgroundColor);
    for (const c of stack.reverse()) {
      const v = rgba(c);
      const a = v.length > 3 ? v[3] : 1;
      if (a > 0) bg = [0, 1, 2].map((i) => v[i] * a + bg[i] * (1 - a));
    }
    const fg = rgba(cs.color);
    const fa = fg.length > 3 ? fg[3] : 1;
    const ink = [0, 1, 2].map((i) => fg[i] * fa + bg[i] * (1 - fa));
    const [hi, lo] = [lum(ink), lum(bg)].sort((a, b) => b - a);
    const ratio = (hi + 0.05) / (lo + 0.05);
    const large = fs >= 24 || (fs >= 18.66 && +cs.fontWeight >= 700);
    if (ratio < (large ? 3 : 4.5))
      out.lowContrast.push({
        el: name(el),
        text: short(own),
        ratio: +ratio.toFixed(2),
      });
  }
  for (let i = 0; i < runs.length; i++) {
    for (let j = i + 1; j < runs.length; j++) {
      const a = runs[i],
        b = runs[j];
      if (a.el === b.el) continue;
      const w = Math.min(a.b.right, b.b.right) - Math.max(a.b.left, b.b.left);
      const h = Math.min(a.b.bottom, b.b.bottom) - Math.max(a.b.top, b.b.top);
      if (w > 2 && h > 3) {
        out.overlap.push({
          a: name(a.el) + " " + short(a.el.textContent),
          b: name(b.el) + " " + short(b.el.textContent),
        });
      }
    }
  }
  // A receipt row's parts the fit dropped for want of width (`.rr-dropped`), by class.
  out.dropped = Array.from(root.querySelectorAll(".rr-dropped")).map(
    (e) =>
      (typeof e.className === "string"
        ? e.className.split(/\s+/)[0]
        : e.tagName) +
      ": " +
      short(e.textContent),
  );
  // R8C items 3 to 7: what the person reads on the level 1 changes.
  out.level1 = !!(document.body && document.body.hasAttribute("data-level1"));
  out.links = Array.from(root.querySelectorAll("a"))
    .filter(vis)
    .map((a) => ({
      text: (a.textContent || "").trim(),
      title: a.getAttribute("title"),
      aria: a.getAttribute("aria-label"),
      h: Math.round(a.getBoundingClientRect().height),
    }));
  const brand = Array.from(root.querySelectorAll(".brand, .sv-brand")).find(
    vis,
  );
  out.brand = brand
    ? {
        color: getComputedStyle(brand).color,
        nameColor: (() => {
          const n = root.querySelector(".head-name, .rr-name");
          return n ? getComputedStyle(n).color : null;
        })(),
        after: getComputedStyle(brand, "::after").content,
        afterWidth: getComputedStyle(brand, "::after").width,
      }
    : null;
  // Q-10931, Q-10932: a wordmark alone on its line, nothing beside it ("Keel |" pointing at nothing): no visible
  // sibling after it, or the next one starts below the wordmark's own line.
  out.brandAlone = Array.from(root.querySelectorAll(".brand, .sv-brand"))
    .filter(vis)
    .filter((b) => {
      const br = b.getBoundingClientRect();
      let next = b.nextElementSibling;
      while (next && !vis(next)) next = next.nextElementSibling;
      return !next || next.getBoundingClientRect().top >= br.bottom - 1;
    })
    .map((b) => name(b.parentElement));
  // A map cell's value against the cell drawn under it (the layer is HTML over the chart's SVG cells).
  out.cellInk = Array.from(root.querySelectorAll(".st-cellwords span"))
    .filter((s) => vis(s) && s.textContent.trim())
    .map((s) => {
      const r = s.getBoundingClientRect();
      const cell = document
        .elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2)
        .find(
          (e) => e.tagName.toLowerCase() === "rect" && e.getAttribute("fill"),
        );
      const rgba = (c) => (c.match(/[\d.]+/g) || []).map(Number);
      const lum = ([r2, g, b]) => {
        const f = (c) =>
          (c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        return 0.2126 * f(r2) + 0.7152 * f(g) + 0.0722 * f(b);
      };
      if (!cell) return { text: s.textContent.trim(), ratio: null };
      const [hi, lo] = [
        lum(rgba(getComputedStyle(s).color)),
        lum(rgba(cell.getAttribute("fill"))),
      ].sort((a, b) => b - a);
      return {
        text: s.textContent.trim(),
        px: parseFloat(getComputedStyle(s).fontSize),
        ratio: +((hi + 0.05) / (lo + 0.05)).toFixed(2),
      };
    });
  // Chart text over chart text, within one chart.
  for (const svg of root.querySelectorAll("svg")) {
    if (!vis(svg)) continue;
    const texts = Array.from(svg.querySelectorAll("text")).filter((t) => {
      const cs = getComputedStyle(t);
      return (
        cs.display !== "none" &&
        cs.visibility !== "hidden" &&
        t.textContent.trim()
      );
    });
    const boxes = texts.map((t) => ({
      t: t.textContent.trim(),
      b: t.getBoundingClientRect(),
    }));
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i].b,
          b = boxes[j].b;
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (w > 1 && h > 1)
          out.svgOverlap.push({ svg: name(svg), a: boxes[i].t, b: boxes[j].t });
      }
      const a = boxes[i].b;
      if (a.right > rr.right + 1 || a.left < rr.left - 1) {
        out.outside.push({
          el: name(svg) + ">text",
          text: boxes[i].t,
          right: Math.round(a.right - rr.right),
        });
      }
    }
  }
  return out;
};

/* Q-11198: wait for the card to finish drawing, not a fixed pause. The card's own timers are a 0 ms re-fit and a
 * 50 ms size-report fallback (host-adapter.js), so "settled" is: fonts loaded, then the frame's layout (scroll size,
 * element count, text length) and every host iframe's height read the same on two consecutive samples, each taken
 * two animation frames apart, at least 60 ms after the wait began. Bounded at `cap` ms: a card still moving then is
 * measured as it stands, as the fixed pause measured it. */
async function settle(page, frame, cap = 2000) {
  const t0 = Date.now();
  await frame.evaluate(() =>
    document.fonts ? document.fonts.ready.then(() => 1) : 1,
  );
  let last = null;
  while (Date.now() - t0 < cap) {
    const inner = await frame.evaluate(
      () =>
        new Promise((r) =>
          requestAnimationFrame(() =>
            requestAnimationFrame(() => {
              const d = document.documentElement;
              r(
                [
                  d.scrollWidth,
                  d.scrollHeight,
                  document.getElementsByTagName("*").length,
                  document.body ? document.body.textContent.length : 0,
                ].join(","),
              );
            }),
          ),
        ),
    );
    const outer =
      frame === page.mainFrame()
        ? ""
        : await page.evaluate(() =>
            Array.from(document.querySelectorAll("iframe"))
              .map((f) => f.style.height)
              .join(","),
          );
    const sig = inner + "|" + outer;
    if (sig === last && Date.now() - t0 >= 60) return;
    last = sig;
  }
}

const { chromium } = require("playwright");
const browser = await chromium.launch();
const out = {};
try {
  for (const [id, c] of Object.entries(cases)) {
    const card = fs.readFileSync(c.card, "utf8");
    const width = c.width;
    const theme = c.theme || "light";
    const host = c.host || "claude";
    const page = await browser.newPage({
      viewport: { width: host === "claude" ? width : width, height: 900 },
      deviceScaleFactor: c.shot ? 2 : 1,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    if (host === "claude") {
      await page.setContent(
        claudePage(
          card,
          c.result,
          width,
          theme,
          c.modes || ["inline", "fullscreen"],
        ),
      );
    } else {
      await page.setContent(chatgptPage(card, c.result, theme));
    }
    let frame = page.mainFrame();
    if (host === "claude") {
      for (let i = 0; i < 50 && frame === page.mainFrame(); i++) {
        frame = page.frames().find((x) => x !== page.mainFrame()) || frame;
        if (frame === page.mainFrame()) await page.waitForTimeout(20);
      }
    }
    await frame.waitForFunction(
      () => !document.querySelector("#card-body[aria-busy='true'] .skeleton"),
      null,
      {
        timeout: 5000,
      },
    );
    await settle(page, frame);
    // `click`, optional: a selector the person taps first (a chart, a disclosure), so what it opens is measured too.
    if (c.click) {
      await frame.click(c.click);
      await settle(page, frame);
    }
    const probe = await frame.evaluate(PROBE, PAGE_BG[host][theme]);
    if (c.shot) {
      fs.mkdirSync(path.dirname(c.shot), { recursive: true });
      const target =
        host === "claude" ? page.locator(".frame") : page.locator("body");
      const type = c.shot.endsWith(".png") ? "png" : "jpeg";
      await target.screenshot({
        path: c.shot,
        type,
        ...(type === "jpeg" ? { quality: 80 } : {}),
      });
    }
    out[id] = { ...probe, errors };
    await page.close();
  }
} finally {
  await browser.close();
}
process.stdout.write(JSON.stringify(out));
