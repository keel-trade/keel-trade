// Draws each screener state of the 2026-12-17 host walk's fixes (lane CARDS:
// Q-10710, Q-10712, Q-10713) in both host dialects and prints what a person
// reads: the card's text, its rows and whether it offers Expand. The Python
// test (tests/test_cards_walk1217_screener.py) holds the expectations.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(
  path.resolve(here, "../../../../../../services/keel-app/package.json"),
);
const { chromium } = require("playwright");
const input = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const browser = await chromium.launch();
const out = {};
try {
  for (const [state, env] of Object.entries(input.states))
    for (const dialect of ["openai", "mcp"])
      for (const width of input.widths || [390, 600]) {
        const json = JSON.stringify(env).replace(/<\//g, "<\\/");
        let html;
        if (dialect === "openai") {
          const shim =
            '<script>window.openai={theme:"dark",displayMode:"inline",maxHeight:1000,toolOutput:' +
            json +
            ',callTool(){return Promise.resolve({})},notifyIntrinsicHeight(){},requestDisplayMode(){return Promise.resolve({mode:"fullscreen"})},openExternal(){}};</script>';
          html = input.html.replace(
            /<body([^>]*)>/,
            (_m, attrs) => "<body" + attrs + ">" + shim,
          );
        } else {
          html =
            '<!doctype html><body><iframe id="f" style="border:0;width:100%"></iframe><script>const f=document.getElementById("f");window.addEventListener("message",e=>{const m=e.data;if(!m||m.jsonrpc!=="2.0")return;function send(x){f.contentWindow.postMessage(x,"*")};if(m.method==="ui/initialize")send({jsonrpc:"2.0",id:m.id,result:{protocolVersion:"2026-01-26",hostContext:{theme:"light",displayMode:"inline",availableDisplayModes:["inline","fullscreen"]}}});if(m.method==="ui/notifications/initialized")send({jsonrpc:"2.0",method:"ui/notifications/tool-result",params:{structuredContent:' +
            json +
            '}});if(m.method==="ui/notifications/size-changed")f.style.height=m.params.height+"px";});f.srcdoc=' +
            JSON.stringify(input.html).replace(/<\//g, "<\\/") +
            ";</script>";
        }
        const page = await browser.newPage({
          viewport: { width, height: 1200 },
        });
        const errors = [];
        page.on("pageerror", (e) => errors.push(e.message));
        await page.setContent(html);
        const frame =
          dialect === "mcp"
            ? page.frames().find((f) => f !== page.mainFrame())
            : page.mainFrame();
        await frame
          .waitForFunction(
            () =>
              !document.querySelector(".skeleton") &&
              document.getElementById("card-body")?.innerText.trim(),
            null,
            { timeout: 5000 },
          )
          .catch(() => null);
        out[`${state}/${dialect}/${width}`] = await frame.evaluate(() => ({
          text: document.getElementById("root").innerText,
          title: (document.querySelector(".sc-title") || {}).textContent || "",
          label: (document.querySelector(".sc-label") || {}).textContent || "",
          count: (document.querySelector(".sc-count") || {}).textContent || "",
          rows: document.querySelectorAll(".sc-rows li").length,
          status:
            (document.querySelector(".sc-status") || {}).textContent || "",
          noExpand: document.body.getAttribute("data-no-expand") === "1",
        }));
        out[`${state}/${dialect}/${width}`].errors = errors;
        await page.close();
      }
} finally {
  await browser.close();
}
process.stdout.write(JSON.stringify(out));
