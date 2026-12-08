#!/usr/bin/env python3
"""网站截图管线：Firefox(WebDriver BiDi) → 全页截图 → 用 PIL 裁剪报告所需区域。

运行（系统 python3 即可，依赖仅标准库 + Pillow）：
    python3 tools/screenshot.py

产物：
    assets/fig_site_overview.png   整页概览（k=5、k-means++、末态、显示归属连线）
    assets/fig_site_clusters.png   地图卡片 + 当前指标卡（裁剪）
    assets/fig_site_compare.png    初始化策略对比面板（已跑完 30 次对比，裁剪）
    screenshot.png                 README 用整页截图

设计说明：
- 使用 file:// 直接加载 index.html，URL 带固定 seed，结果可复现；
- 通过页面暴露的 window.LAB 把状态推到"末态"，再等待动画结束；
- BiDi 只提供整页/视口截图，元素级裁剪由 PIL 按 getBoundingClientRect 计算。
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bidi import BidiSession  # noqa: E402

# 注意：仓库路径含中文，必须用 as_uri() 转成合法 file:// URL（BiDi 不接受裸中文）
URL = pathlib.Path(ROOT, "index.html").resolve().as_uri() + "?seed=20261208"
ASSETS = os.path.join(ROOT, "assets")


def _js(s, expr):
    return s.js(expr)


def wait_idle(s, timeout=25.0):
    """等待 LAB 动画结束（finish 后动画回放可能仍在进行）。"""
    s.wait_js("window.LAB && !LAB.isBusy()", timeout=timeout)
    time.sleep(0.8)


def shot_full(s, path):
    s.screenshot(path, full_page=True)
    print("  ->", os.path.relpath(path, ROOT), flush=True)


def crop(path, box, out_path, pad=0):
    """用系统 Python 的 Pillow 裁剪（BiDi 截图坐标 = CSS 像素）。"""
    from PIL import Image
    im = Image.open(path)
    x, y, w, h = box
    x0 = max(0, int(x) - pad)
    y0 = max(0, int(y) - pad)
    x1 = min(im.width, int(x + w) + pad)
    y1 = min(im.height, int(y + h) + pad)
    im.crop((x0, y0, x1, y1)).save(out_path)
    print("  ->", os.path.relpath(out_path, ROOT), f"({x1 - x0}x{y1 - y0})", flush=True)


def element_box(s, selector):
    """返回元素相对整页的像素矩形（BiDi 返回值需经 JSON 序列化再解析）。"""
    js = f"""(() => {{
        const el = document.querySelector({json.dumps(selector)});
        if (!el) return "";
        const r = el.getBoundingClientRect();
        return JSON.stringify({{x: r.left + scrollX, y: r.top + scrollY,
                               w: r.width, h: r.height}});
    }})()"""
    raw = s.js(js)
    return json.loads(raw) if raw else None


def main():
    os.makedirs(ASSETS, exist_ok=True)
    full = os.path.join(ASSETS, "_site_fullpage.png")

    with BidiSession(width=1600, height=1100) as s:
        print("[1/5] 打开网站并等待 LAB 就绪…", flush=True)
        s.navigate(URL)
        s.wait_js("window.LAB && window.LAB.version", timeout=25)
        # 收集页面错误，便于排查
        s.js("window.__SHOT_ERRORS__=[];"
             "window.addEventListener('error',e=>window.__SHOT_ERRORS__.push(String(e.message)));")
        s.js("LAB.setPreset('workday', 20261208); LAB.setK(5); LAB.setInit('kmeans++');")
        s.js("LAB.finish()")
        wait_idle(s)
        # 打开"显示归属连线"，更直观展示簇归属
        s.js("(() => {const t=document.getElementById('link-toggle');"
             "if(t && !(t.checked||t.classList.contains('on'))) t.click();})()")
        time.sleep(1.0)

        state = s.js("JSON.stringify(LAB.getState())")
        metrics = s.js("JSON.stringify(LAB.getMetrics())")
        print("  state  =", state, flush=True)
        print("  metrics=", metrics, flush=True)
        errs = s.js("JSON.stringify(window.__SHOT_ERRORS__)")
        if errs and errs != "[]":
            print("  !! 页面错误:", errs, flush=True)

        print("[2/5] 整页截图…", flush=True)
        shot_full(s, full)
        shot_full(s, os.path.join(ASSETS, "fig_site_overview.png"))
        shot_full(s, os.path.join(ROOT, "screenshot.png"))

        print("[3/5] 裁剪地图 + 指标区…", flush=True)
        map_box = element_box(s, "#map-card")
        metrics_box = element_box(s, "#metrics")
        if map_box and metrics_box:
            # 地图卡片与指标卡在同一行：取二者并集
            x = min(map_box["x"], metrics_box["x"])
            y = min(map_box["y"], metrics_box["y"])
            x2 = max(map_box["x"] + map_box["w"], metrics_box["x"] + metrics_box["w"])
            y2 = max(map_box["y"] + map_box["h"], metrics_box["y"] + metrics_box["h"])
            crop(full, (x, y, x2 - x, y2 - y),
                 os.path.join(ASSETS, "fig_site_clusters.png"), pad=8)
        else:
            print("  !! 未找到 #map-card / #metrics，跳过裁剪", flush=True)

        print("[4/5] 运行初始化 30 次对比并截图…", flush=True)
        s.js("LAB.runComparison(30)", await_promise=True)
        s.wait_js("document.getElementById('compare-panel') && "
                  "!document.getElementById('compare-panel').innerText.includes('点击下方按钮')",
                  timeout=30)
        time.sleep(0.8)
        shot_full(s, full)
        cmp_box = element_box(s, "#compare-panel")
        if cmp_box:
            crop(full, (cmp_box["x"], cmp_box["y"], cmp_box["w"], cmp_box["h"]),
                 os.path.join(ASSETS, "fig_site_compare.png"), pad=8)
        else:
            print("  !! 未找到 #compare-panel，跳过裁剪", flush=True)

        print("[5/5] 收集状态并关闭浏览器…", flush=True)
        print("  comparison =", s.js(
            "JSON.stringify(window.__CMP_RESULT__ || (LAB.getComparison ? LAB.getComparison() : 'n/a'))"
        )[:400], flush=True)

    if os.path.exists(full):
        os.remove(full)
    print("完成。产物：assets/fig_site_overview.png, fig_site_clusters.png, "
          "fig_site_compare.png, screenshot.png", flush=True)


if __name__ == "__main__":
    main()
