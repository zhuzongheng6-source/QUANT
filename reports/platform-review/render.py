"""Render the platform review HTML to a print-quality PDF using local Chrome + CDP."""
import base64
import json
import os
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websocket
import pypdfium2 as pdfium
from pypdf import PdfWriter, PdfReader

ROOT = Path("/Users/freedom/项目/QUANT/reports/platform-review")
SRC = ROOT / "index.html"
OUT = ROOT / "QUANT-平台说明与讨论综述.pdf"
TMP = Path("/tmp/quant_pdf")
TMP.mkdir(exist_ok=True)

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9333
PROFILE = "/tmp/chrome-quant-pdf"


def wait_http(url, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                return r.read()
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(url)


def start_chrome():
    shutil.rmtree(PROFILE, ignore_errors=True)
    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
         "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
         "--disable-software-rasterizer", "--disable-crash-reporter",
         "--crash-dumps-dir=/tmp/cdump", "--hide-scrollbars",
         "--force-color-profile=srgb", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_http(f"http://127.0.0.1:{PORT}/json/version")
    return proc


def new_target(url):
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(url, safe=':/')}", method="PUT")
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=60)
        self.n = 0

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    def js(self, expr):
        return self.call("Runtime.evaluate", expression=expr, awaitPromise=True,
                         returnByValue=True)["result"].get("value")


FOOTER = """
<div style="width:100%;font-size:8px;color:#8b98a5;font-family:'PingFang SC','Hiragino Sans GB',sans-serif;
            padding:0 17mm;display:flex;justify-content:space-between;align-items:center;">
  <span>QUANT · 个人量化工作台 — 平台说明与讨论综述</span>
  <span><span class="pageNumber"></span></span>
</div>"""
HEADER = "<div></div>"


def print_pdf(cdp, path, margins, header_footer):
    res = cdp.call("Page.printToPDF", printBackground=True, paperWidth=8.27, paperHeight=11.69,
                   marginTop=margins[0], marginBottom=margins[1], marginLeft=margins[2],
                   marginRight=margins[3], displayHeaderFooter=header_footer,
                   headerTemplate=HEADER, footerTemplate=FOOTER, preferCSSPageSize=False,
                   scale=1.0)
    Path(path).write_bytes(base64.b64decode(res["data"]))
    return res.get("pageCount") or len(PdfReader(path).pages)




TOC_TITLES = ["01 定位与边界", "02 设计哲学", "03 架构与模块", "04 六条主链路", "05 已有结果",
              "06 护栏与局限", "07 五个阶段与十六段会话", "08 阶段一：先立规矩",
              "09 阶段二：数据与引擎", "10 阶段三：因子与否定",
              "11 阶段四：策略与资金约束", "12 阶段五：平台化与市场选择",
              "13 十条共识", "14 路线图", "附录：术语"]


def page_numbers(body_pdf):
    doc = pdfium.PdfDocument(str(body_pdf))
    texts = [doc[i].get_textpage().get_text_range().replace("\n", "") for i in range(len(doc))]
    nums = []
    for t in TOC_TITLES:
        hit = next((i + 1 for i in range(2, len(texts)) if t in texts[i]), 0)
        nums.append(hit)
    return nums


def main():
    proc = start_chrome()
    try:
        target = new_target(SRC.as_uri())
        cdp = CDP(target["webSocketDebuggerUrl"])
        print("enabling", flush=True)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        print("navigating", flush=True)
        cdp.call("Page.navigate", url=SRC.as_uri())
        for _ in range(120):
            if cdp.js("document.readyState") == "complete":
                break
            time.sleep(0.2)
        cdp.js("document.fonts.ready.then(()=>true)")
        time.sleep(0.8)

        print("loaded", flush=True)
        # 1) cover only, zero margins, full bleed
        cdp.js("document.documentElement.classList.add('to-cover')")
        time.sleep(0.3)
        cover = TMP / "cover.pdf"
        print("cover pages:", print_pdf(cdp, cover, (0, 0, 0, 0), False))

        print("cover done", flush=True)
        # 2) body only, margins + footer page numbers
        cdp.js("document.documentElement.classList.remove('to-cover');"
               "document.documentElement.classList.add('to-body')")
        time.sleep(0.4)
        body = TMP / "body.pdf"
        print("body pages:", print_pdf(cdp, body, (0.55, 0.72, 0, 0), True))

        body2 = TMP / "body2.pdf"
        nums = page_numbers(body)
        print("toc numbers:", nums)
        cdp.js("(()=>{const ns=%s;const els=[...document.querySelectorAll('.toc .pg')];"
               "els.forEach((e,i)=>{e.textContent=ns[i]?String(ns[i]):'';});return els.length;})()" % json.dumps(nums))
        time.sleep(0.3)
        n2 = print_pdf(cdp, body2, (0.55, 0.72, 0, 0), True)
        print("body pages (pass 2):", n2)

        writer = PdfWriter()
        for p in PdfReader(cover).pages:
            writer.add_page(p)
        for p in PdfReader(body2).pages:
            writer.add_page(p)
        writer.add_metadata({
            "/Title": "QUANT 个人量化工作台 · 平台说明与讨论综述",
            "/Author": "DeepSeek Harness · lead",
            "/Subject": "个人量化研究工作台说明与 2026-11-15 至 11-26 会话综述",
            "/Keywords": "量化, SPY, BIL, 回测, 冻结快照, 对账, DSR, 美股, A股",
        })
        with OUT.open("wb") as f:
            writer.write(f)
        print("wrote", OUT, len(PdfReader(OUT).pages), "pages")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
