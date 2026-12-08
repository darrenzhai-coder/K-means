#!/usr/bin/env python3
"""网站（index.html）独立 QA 脚本：功能 / LAB API / 交互 / 布局 / 指标 / 性能。

由 qa-reviewer 编写，只读仓库交付物、只写 qa/ 目录（截图写入 qa/shots/）。
不修改 index.html，不复用开发者自测脚本，所有断言独立实现。

运行：
    cd <仓库根>
    python3 qa/test_site.py            # 全部检查
    python3 qa/test_site.py --quick    # 跳过耗时的响应式布局与截图

依赖：系统 python3 + 无头 Firefox（tools/bidi.py，纯标准库）；截图另存 qa/shots/。
退出码：0=全部通过；1=有失败项（失败项汇总在末尾）。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from bidi import BidiSession  # noqa: E402

INDEX = ROOT / "index.html"
SHOTS = ROOT / "qa" / "shots"
BASE_URL = INDEX.resolve().as_uri()

RESULTS: list[dict] = []
SHOT_COUNT = 0


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def record(check_id: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"id": check_id, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {check_id}: {detail}", flush=True)
    return ok


def jsj(s, expr: str):
    """执行 JS 表达式并把结果 JSON 化后解析（规避 BiDi RemoteValue 包装）。"""
    raw = s.js("JSON.stringify(" + expr + ")")
    return json.loads(raw) if raw is not None else None


def js_throws(s, expr: str) -> bool:
    try:
        s.js(expr)
        return False
    except RuntimeError:
        return True


def wait_idle(s, timeout: float = 40.0) -> bool:
    try:
        s.wait_js("window.LAB && !LAB.isBusy()", timeout=timeout)
        return True
    except (TimeoutError, RuntimeError):
        return False


def shot(s, name: str, full_page: bool = True) -> None:
    global SHOT_COUNT
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / name
    s.screenshot(str(path), full_page=full_page)
    SHOT_COUNT += 1
    print(f"       screenshot -> qa/shots/{name} ({path.stat().st_size} B)", flush=True)


def install_error_capture(s) -> None:
    """在文档脚本执行前注入错误收集器（file:// 页面没有内置错误上报）。"""
    decl = """() => {
      window.__QA_ERRORS__ = [];
      window.addEventListener('error', e => window.__QA_ERRORS__.push('error: ' + e.message));
      window.addEventListener('unhandledrejection',
        e => window.__QA_ERRORS__.push('rejection: ' + String(e.reason)));
      const ce = console.error;
      console.error = function () {
        window.__QA_ERRORS__.push('console.error: ' + Array.from(arguments).join(' '));
        return ce.apply(console, arguments);
      };
    }"""
    for method in ("script.addPreloadScript",):
        try:
            s._cmd(method, {"functionDeclaration": decl})
            return
        except Exception:  # noqa: BLE001
            pass


def new_page(s, query: str = "?seed=20261208") -> None:
    s.navigate(BASE_URL + query)
    s.wait_js("window.LAB && LAB.version", timeout=30)


# ---------------------------------------------------------------------------
# A1. file:// 直接打开、无控制台错误、无外部资源
# ---------------------------------------------------------------------------
def test_boot(s) -> None:
    new_page(s)
    record("A1.1 LAB 就绪", jsj(s, "LAB.version") == "1.0.0",
           "version=" + str(jsj(s, "LAB.version")))
    resources = jsj(s, "performance.getEntriesByType('resource').map(e => e.name)")
    record("A1.2 无外部资源请求", resources == [], f"resource entries={resources}")
    # 页面不应有指向外部的 script/link/img 标签；唯一允许的是 GitHub 链接文本
    ext = jsj(s, """(() => {
        const bad = [];
        document.querySelectorAll('script[src],link[href],img[src],iframe[src]')
          .forEach(el => bad.push(el.tagName + ':' + (el.src || el.href)));
        return bad;
    })()""")
    record("A1.3 无外链 script/link/img/iframe", ext == [], f"外部标签={ext}")

    # 默认自动播放：420ms 后自动开始，等它自己跑完一轮
    try:
        s.wait_js("!LAB.isBusy() && (LAB.getState().phase === 'playing' "
                  "|| LAB.getState().phase === 'done')", timeout=8)
    except (TimeoutError, RuntimeError):
        pass
    ok = wait_idle(s, 40)
    st = jsj(s, "LAB.getState()")
    record("A1.4 默认自动播放完成一轮", ok and st["phase"] == "done" and st["iteration"] == st["iters"] > 0,
           f"state={st}")
    errs = jsj(s, "window.__QA_ERRORS__ || []")
    record("A1.5 加载与自动播放无控制台错误", errs == [], f"errors={errs}")
    shot(s, "01_default_autoplay.png")


# ---------------------------------------------------------------------------
# A2. LAB API 行为
# ---------------------------------------------------------------------------
def test_api(s) -> None:
    new_page(s, "?seed=20261208&noplay=1")
    st = jsj(s, "LAB.getState()")
    need = {"preset", "seed", "k", "init", "phase", "iteration", "iters"}
    record("A2.1 getState 结构", need <= set(st), f"{st}")

    ds = jsj(s, "LAB.getDataset()")
    ok_ds = (isinstance(ds, list) and len(ds) == 240
             and all(set(p) == {"x", "y", "w"} for p in ds)
             and all(isinstance(p["w"], int) and 3 <= p["w"] <= 50 for p in ds)
             and all(0 <= p["x"] <= 6000 and 0 <= p["y"] <= 4000 for p in ds))
    total_w = sum(p["w"] for p in ds)
    record("A2.2 getDataset 结构/N=240/坐标边界/权重范围", ok_ds,
           f"n={len(ds)} totalW={total_w} w∈[{min(p['w'] for p in ds)},{max(p['w'] for p in ds)}]")
    record("A2.3 workday 总单量=4845", total_w == 4845, f"totalW={total_w}")

    # setSeed 决定性与重生成
    s.js("LAB.setSeed(12345)")
    ds_a = jsj(s, "LAB.getDataset()")
    s.js("LAB.setSeed(12345)")
    ds_b = jsj(s, "LAB.getDataset()")
    s.js("LAB.setSeed(20261208)")
    ds_0 = jsj(s, "LAB.getDataset()")
    record("A2.4 setSeed 可复现且改变数据", ds_a == ds_b and ds_a != ds_0,
           f"seed12345 n={len(ds_a)} sameSeedRepro={ds_a == ds_b} diffFromDefault={ds_a != ds_0}")

    # 重新生成按钮：seed+1
    before = jsj(s, "LAB.getState().seed")
    s.js("document.getElementById('btn-reseed').click()")
    after = jsj(s, "LAB.getState().seed")
    record("A2.5 重新生成按钮 seed+1", after == before + 1, f"{before} -> {after}")

    # setPreset：默认保持种子，重新生成数据
    s.js("LAB.setPreset('workday', 20261208)")
    n_before = jsj(s, "LAB.getDataset().length")
    tot_wd = sum(p["w"] for p in jsj(s, "LAB.getDataset()"))
    s.js("LAB.setPreset('weekend')")
    st_w = jsj(s, "LAB.getState()")
    tot_we = sum(p["w"] for p in jsj(s, "LAB.getDataset()"))
    record("A2.6 setPreset('weekend')", st_w["preset"] == "weekend" and tot_we != tot_wd and n_before == 240,
           f"preset={st_w['preset']} totalW {tot_wd}->{tot_we}")
    s.js("LAB.setPreset('random', 777)")
    st_r = jsj(s, "LAB.getState()")
    tot_r = sum(p["w"] for p in jsj(s, "LAB.getDataset()"))
    record("A2.7 setPreset('random', seed)", st_r["preset"] == "random" and st_r["seed"] == 777,
           f"state={st_r} totalW={tot_r}")
    record("A2.8 非法 setPreset 抛错", js_throws(s, "LAB.setPreset('nope')"), "")
    s.js("LAB.setPreset('workday', 20261208)")

    # setK 2..8 + 非法值
    k_ok, k_detail = True, []
    for k in range(2, 9):
        st = jsj(s, f"LAB.setK({k})")
        res = jsj(s, "LAB.getResult()")
        met = jsj(s, "LAB.getMetrics()")
        good = (st["k"] == k and len(res["centroids"]) == k and len(res["assign"]) == 240
                and met["iters"] > 0 and met["sse"] == res["sse"])
        k_ok &= good
        k_detail.append(f"k={k}:iters={met['iters']},sse={met['sse']:.3e}")
    record("A2.9 setK(2..8) 全部可重算且结果结构正确", k_ok, "; ".join(k_detail))
    bad_k = [js_throws(s, "LAB.setK(1)"), js_throws(s, "LAB.setK(9)"),
             js_throws(s, "LAB.setK(2.5)"), js_throws(s, "LAB.setK('x')")]
    record("A2.10 非法 k 抛错(1/9/2.5/'x')", all(bad_k), f"throws={bad_k}")

    # setInit
    s.js("LAB.setInit('random')")
    st = jsj(s, "LAB.getState()")
    a = jsj(s, "LAB.getMetrics().sse")
    s.js("LAB.setInit('kmeans++')")
    st2 = jsj(s, "LAB.getState()")
    record("A2.11 setInit 两种方式", st["init"] == "random" and st2["init"] == "kmeans++",
           f"random sse={a:.4e}")
    record("A2.12 非法 setInit 抛错", js_throws(s, "LAB.setInit('x')"), "")

    # finish：同步定格末态
    s.js("LAB.setK(5); LAB.setInit('kmeans++'); LAB.reset()")
    fin = jsj(s, """(() => {
        const t0 = performance.now();
        LAB.finish();
        const dt = performance.now() - t0;
        const st = LAB.getState(), m = LAB.getMetrics();
        return {dt, st, m, busy: LAB.isBusy(),
                chip: document.getElementById('phaseText').textContent};
    })()""")
    record("A2.13 finish 同步跳到末态", fin["busy"] is False and fin["st"]["phase"] == "done"
           and fin["st"]["iteration"] == fin["st"]["iters"] > 0 and fin["m"] is not None,
           f"state={fin['st']} busy={fin['busy']} dt={fin['dt']:.2f}ms")
    record("A2.14 finish 阶段文字显示收敛信息", "收敛完成" in fin["chip"], fin["chip"])
    met = fin["m"]
    record("A2.15 getMetrics 字段完整", set(met) >= {"sse", "meanDist", "maxDist", "coverage",
                                                    "loadRatio", "iters", "ms"},
           f"keys={sorted(met)}")

    # reset -> 初始中心状态，不自动播放
    s.js("LAB.reset()")
    st = jsj(s, "LAB.getState()")
    time.sleep(0.9)
    st2 = jsj(s, "LAB.getState()")
    record("A2.16 reset 回到第 0 轮且不自动播放", st["iteration"] == 0 and st["phase"] == "idle"
           and st2["iteration"] == 0, f"after reset={st} wait0.9s={st2}")

    # run/pause/step
    s.js("LAB.run()")
    busy = jsj(s, "LAB.isBusy()")
    st = jsj(s, "LAB.getState()")
    disabled = jsj(s, "[document.getElementById('btn-run').disabled,"
                     " document.getElementById('btn-pause').disabled]")
    record("A2.17 run 进入播放且按钮 disabled 正确", busy and st["phase"] == "playing"
           and disabled == [True, False], f"busy={busy} state={st} disabled(run,pause)={disabled}")
    s.js("LAB.pause()")
    st = jsj(s, "LAB.getState()")
    record("A2.18 pause 进入暂停", st["phase"] == "paused", f"state={st}")
    wait_idle(s, 10)
    s.js("LAB.reset()")
    t0 = jsj(s, "LAB.getState().iteration")
    s.js("LAB.step()")
    t1 = jsj(s, "LAB.getState().iteration")
    record("A2.19 step 单步前进 1 轮", t1 == t0 + 1, f"{t0} -> {t1}")
    s.js("LAB.finish()")

    # finish 与动画的竞态：run 后立刻 finish
    s.js("LAB.reset()")
    race = jsj(s, """(() => {
        LAB.run();
        const b1 = LAB.isBusy();
        LAB.finish();
        return {b1, b2: LAB.isBusy(), st: LAB.getState()};
    })()""")
    record("A2.20 run 后立即 finish 无竞态", race["b1"] is True and race["b2"] is False
           and race["st"]["phase"] == "done", f"{race}")

    # onIdle：空闲时异步回调；播放中等待结束后回调
    idle_a = s.js("new Promise(res => LAB.onIdle(() => res('idle-now')))", await_promise=True)
    s.js("LAB.reset(); LAB.run()")
    t_start = time.time()
    idle_b = s.js("new Promise(res => LAB.onIdle(() => res('after-play')))", await_promise=True)
    elapsed = time.time() - t_start
    record("A2.21 onIdle 空闲/播放结束均触发", idle_a == "idle-now" and idle_b == "after-play",
           f"idle={idle_a} playing={idle_b} wait={elapsed:.1f}s")
    errs = jsj(s, "window.__QA_ERRORS__ || []")
    record("A2.22 API 测试期间无控制台错误", errs == [], f"errors={errs}")

    # getResult 内部一致性
    s.js("LAB.setK(5); LAB.setInit('kmeans++'); LAB.finish()")
    r = jsj(s, "LAB.getResult()")
    m = jsj(s, "LAB.getMetrics()")
    ok = (len(r["assign"]) == 240 and all(0 <= a < 5 for a in r["assign"])
          and len(r["centroids"]) == 5 and len(r["dataset"]) == 240
          and r["sse"] == m["sse"] and r["iters"] == m["iters"])
    loads = [c["load"] for c in r["centroids"]]
    counts = [c["count"] for c in r["centroids"]]
    record("A2.23 getResult 与 getMetrics/数据集一致", ok, f"sse={r['sse']:.4e} iters={r['iters']}")
    record("A2.24 站点 load 之和=总单量、count 之和=N",
           abs(sum(loads) - sum(p["w"] for p in r["dataset"])) < 1e-6 and sum(counts) == 240,
           f"Σload={sum(loads)} Σcount={sum(counts)}")

    # runComparison 返回结构与 DOM 一致性
    cmp_start = time.time()
    raw = s.js("""(async () => {
        const t0 = performance.now();
        const r = await LAB.runComparison(30);
        const dt = performance.now() - t0;
        return JSON.stringify({r, dt,
          chart: (document.getElementById('cmpChart').innerHTML || '').includes('<svg'),
          conclusion: document.getElementById('cmpConclusion').textContent,
          stateText: document.getElementById('cmpState').textContent,
          panelText: document.getElementById('compare-panel').innerText});
    })()""", await_promise=True)
    cmp = json.loads(raw)
    cmp_wall = time.time() - cmp_start
    r = cmp["r"]
    ok_struct = (set(r) >= {"random", "pp", "runs", "k"} and r["runs"] == 30 and r["k"] == 5
                 and set(r["random"]) >= {"best", "mean", "worst", "std", "hitRate"}
                 and set(r["pp"]) >= {"best", "mean", "worst", "std", "hitRate"}
                 and 0 <= r["random"]["hitRate"] <= 1 and 0 <= r["pp"]["hitRate"] <= 1)
    record("A2.25 runComparison(30) 返回结构", ok_struct,
           f"runs={r['runs']} k={r['k']} random={ {kk: r['random'][kk] for kk in ('best','mean','worst','hitRate')} }")
    imp = (r["random"]["mean"] - r["pp"]["mean"]) / r["random"]["mean"] * 100
    ok_dom = cmp["chart"] and cmp["stateText"].strip() != "" and "%" in cmp["conclusion"]
    record("A2.26 runComparison 后 DOM 更新", ok_dom,
           f"svg={cmp['chart']} stateText={cmp['stateText']!r} conclusion={cmp['conclusion'][:70]!r}")
    record("A2.27 结论文字含与返回值一致的平均改善百分比",
           f"{imp:.1f}" in cmp["conclusion"] or f"{imp:.2f}" in cmp["conclusion"],
           f"computed meanImprovement={imp:.2f}%")
    record("A2.28 runComparison 耗时", True, f"页面内 {cmp['dt']:.1f}ms / 墙钟 {cmp_wall * 1000:.0f}ms")
    shot(s, "02_compare_panel.png")

    # k 改变后对比结果失效
    s.js("LAB.setK(6)")
    panel = jsj(s, "document.getElementById('compare-panel').innerText")
    record("A2.29 改 k 后对比面板失效重算", "点击下方按钮" in panel, panel.replace("\n", " ")[:80])

    # runs 参数：显式次数应被采用（5 次，快速）
    rr = json.loads(s.js("(async () => JSON.stringify(await LAB.runComparison(5)))()",
                         await_promise=True))
    record("A2.30 runComparison(5) 按指定次数运行", rr is not None and rr.get("runs") == 5,
           f"runs={rr.get('runs') if rr else None}")
    s.js("LAB.setK(5); LAB.reset()")


# ---------------------------------------------------------------------------
# A5. 指标正确性 / 算法不变量
# ---------------------------------------------------------------------------
def test_metrics_and_algorithm(s) -> None:
    new_page(s, "?seed=20261208&noplay=1")
    s.js("LAB.setK(5); LAB.finish()")
    r = jsj(s, "LAB.getResult()")
    m = jsj(s, "LAB.getMetrics()")

    # 用 QA 独立实现重算（不调用 LAB._metrics / 页面内部函数）
    recomputed = jsj(s, """(() => {
        const ds = LAB.getDataset(), res = LAB.getResult(), k = res.centroids.length;
        const loads = new Array(k).fill(0), counts = new Array(k).fill(0);
        let sse = 0, sumWD = 0, maxD = 0, coverW = 0, totalW = 0;
        for (let i = 0; i < ds.length; i++) {
          const p = ds[i], c = res.assign[i], q = res.centroids[c];
          const dx = p.x - q.x, dy = p.y - q.y, d = Math.sqrt(dx*dx + dy*dy);
          sse += p.w * d * d; sumWD += p.w * d; totalW += p.w;
          if (d > maxD) maxD = d;
          if (d <= 1500) coverW += p.w;
          loads[c] += p.w; counts[c] += 1;
        }
        const meanLoad = totalW / k;
        return {sse, meanDist: sumWD / totalW, maxDist: maxD,
                coverage: coverW / totalW, loadRatio: Math.max(...loads) / meanLoad,
                loads, counts};
    })()""")
    def rel(a, b):
        return abs(a - b) / max(1e-12, abs(a), abs(b))
    ok = all(rel(recomputed[x], m[x]) < 1e-12 for x in ("sse", "meanDist", "maxDist",
                                                        "coverage", "loadRatio"))
    record("A5.1 getMetrics 与独立重算一致", ok,
           "; ".join(f"{x}: {recomputed[x]:.6g} vs {m[x]:.6g}" for x in
                     ("sse", "meanDist", "maxDist", "coverage", "loadRatio")))

    # LAB._metrics 与独立重算一致
    lm = jsj(s, "LAB._metrics(LAB.getDataset(), LAB.getResult().centroids, LAB.getResult().assign)")
    record("A5.2 LAB._metrics 与独立重算一致",
           all(rel(lm[x], recomputed[x]) < 1e-12 for x in ("sse", "meanDist", "maxDist",
                                                           "coverage", "loadRatio")),
           f"sse={lm['sse']:.6g}")

    # 各 k / 两种初始化的算法不变量
    inv_ok, inv_detail = True, []
    qa_ds = jsj(s, "LAB.getDataset()")
    for k in (2, 5, 8):
        for init in ("kmeans++", "random"):
            raw = s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), %d, '%s', 20261208))"
                       % (k, init))
            res = json.loads(raw)
            res["dataset"] = qa_ds
            hist = res["history"]
            mono = all(hist[i + 1]["sse"] <= hist[i]["sse"] * (1 + 1e-12)
                       for i in range(len(hist) - 1))
            # 末态分配 = 最近中心
            nearest = True
            for p, a in zip(res["dataset"], res["assign"]):
                ds2 = [(p["x"] - c["x"]) ** 2 + (p["y"] - c["y"]) ** 2
                       for c in res["centroids"]]
                if min(range(len(ds2)), key=lambda j: ds2[j]) != a:
                    nearest = False
                    break
            sse_ok = abs(hist[-1]["sse"] - res["sse"]) <= 1e-9 * max(1, abs(res["sse"]))
            nonempty = len({c for c in res["assign"]}) == k
            inv_ok &= mono and nearest and sse_ok and nonempty
            inv_detail.append(f"k={k},{init}: mono={mono},nearest={nearest},sse={sse_ok},"
                              f"nonempty={nonempty},iters={res['iters']}")
    record("A5.3 _kmeans 不变量（SSE 严格不增/末态最近/簇数=k）", inv_ok,
           " | ".join(inv_detail))

    # 空簇重定位：3 个坐标位置、k=5，必然出现空簇
    raw = s.js("""JSON.stringify(LAB._kmeans((() => {
        const pts = [];
        for (let i = 0; i < 6; i++) pts.push({x: (i % 3) * 1000, y: (i % 3) * 500, w: 10 + i});
        pts.push({x: 0, y: 0, w: 30});
        return pts;
    })(), 5, 'random', 12345))""")
    edge = json.loads(raw)
    empties = [i for i, ld in enumerate(edge["metrics"]["loads"]) if ld == 0]
    # 说明：当 k > 不同坐标数时，按 SPEC 的"重定位到最远点"策略无法让所有簇非空
    # （重定位点仍会被更近的簇抢走），这是 SPEC 语义边界，记录为 INFO 而非失败。
    record("A5.4 空簇重定位触发且不崩溃", edge["emptyResets"] > 0,
           f"emptyResets={edge['emptyResets']} 最终空簇下标={empties} SSE={edge['sse']:.3g} "
           f"（k=5 > 不同坐标数 3，属 SPEC 语义边界）")

    # 真实数据（240 点）上检查 k 个簇是否都非空
    empty_cases = []
    for preset in ("workday", "weekend", "random"):
        s.js(f"LAB.setPreset('{preset}', 20261208)")
        ds2 = jsj(s, "LAB.getDataset()")
        for k in (2, 5, 8):
            for init in ("kmeans++", "random"):
                res = json.loads(s.js(
                    f"JSON.stringify(LAB._kmeans(LAB.getDataset(), {k}, '{init}', 20261208))"))
                if len({a for a in res["assign"]}) != k:
                    empty_cases.append(f"{preset}/k={k}/{init}")
        s.js("LAB.setPreset('workday', 20261208)")
    record("A5.4b 真实数据集 k=2/5/8 两种初始化最终均为 k 个非空簇",
           empty_cases == [], f"出现空簇的组合={empty_cases}")

    # k=1 / k=N / 重复点 / 极远点 / 非法参数
    ds = jsj(s, "LAB.getDataset()")
    res1 = json.loads(s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), 1, 'kmeans++', 1))"))
    rec = jsj(s, """(() => {const ds = LAB.getDataset(); let totalW = 0, sw = 0;
        for (const p of ds) { totalW += p.w; sw += p.w * p.x; }
        return {n: ds.length, totalW};})()""")
    record("A5.5 _kmeans k=1 可用", len(res1["centroids"]) == 1 and res1["sse"] > 0
           and len(res1["assign"]) == 240, f"iters={res1['iters']} sse={res1['sse']:.3e}")
    resN = json.loads(s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), 240, 'random', 7))"))
    record("A5.6 _kmeans k=N=240 可用（每点自成一簇 SSE≈0）",
           len(resN["centroids"]) == 240 and resN["sse"] < 1e-6,
           f"iters={resN['iters']} sse={resN['sse']}")
    dup = json.loads(s.js("""JSON.stringify(LAB._kmeans(
        Array.from({length: 10}, () => ({x: 100, y: 200, w: 5})), 3, 'kmeans++', 3))"""))
    record("A5.7 全部重复点不崩溃", dup["sse"] == 0 and len(dup["centroids"]) == 3,
           f"sse={dup['sse']} iters={dup['iters']}")
    far = json.loads(s.js("""JSON.stringify(LAB._kmeans(
        [{x: 0, y: 0, w: 1}, {x: 6000, y: 4000, w: 1},
         {x: 1e9, y: -1e9, w: 1}, {x: 3000, y: 2000, w: 1}], 2, 'kmeans++', 5))"""))
    finite = s.js("""(() => {const r = LAB._kmeans(
        [{x: 0, y: 0, w: 1}, {x: 6000, y: 4000, w: 1},
         {x: 1e9, y: -1e9, w: 1}, {x: 3000, y: 2000, w: 1}], 2, 'kmeans++', 5);
        return Number.isFinite(r.sse) && r.centroids.every(c => Number.isFinite(c.x) && Number.isFinite(c.y));})()""")
    record("A5.8 极远点/大坐标无 NaN/Infinity", finite, f"sse={far['sse']:.4g}")
    bad_cases = [
        ("k=0", "LAB._kmeans(LAB.getDataset(), 0, 'kmeans++', 1)"),
        ("k=N+1", "LAB._kmeans(LAB.getDataset(), 241, 'kmeans++', 1)"),
        ("k=2.5", "LAB._kmeans(LAB.getDataset(), 2.5, 'kmeans++', 1)"),
        ("空数组", "LAB._kmeans([], 2, 'kmeans++', 1)"),
        ("null", "LAB._kmeans(null, 2, 'kmeans++', 1)"),
    ]
    bad_res = [js_throws(s, expr) for _, expr in bad_cases]
    record("A5.9 _kmeans 非法 k / 空输入抛错", all(bad_res),
           "; ".join(f"{name}:{'threw' if r else 'NO-THROW'}" for (name, _), r in zip(bad_cases, bad_res)))
    # init 参数非法：修复后 JS 与 Python 一致，均应抛错
    js_invalid_init_throws = js_throws(s, "LAB._kmeans(LAB.getDataset(), 3, 'bogus', 1)")
    record("A5.9b _kmeans 非法 init 抛错（与 Python ValueError 语义一致）",
           js_invalid_init_throws,
           f"JS 抛错={js_invalid_init_throws}；空 init 应回退默认 kmeans++，"
           f"异常 init 应拒绝")

    # 种子确定性
    a = s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), 5, 'kmeans++', 42).sse)")
    b = s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), 5, 'kmeans++', 42).sse)")
    c = s.js("JSON.stringify(LAB._kmeans(LAB.getDataset(), 5, 'kmeans++', 43).sse)")
    record("A5.10 _kmeans 同 seed 确定、不同 seed 可不同", a == b, f"seed42={a}, seed43={c}")


# ---------------------------------------------------------------------------
# A3. 交互（DOM 点击 / 滑块 / 开关 / 悬停 / 键盘）
# ---------------------------------------------------------------------------
def test_interactions(s) -> None:
    new_page(s, "?seed=20261208&noplay=1")

    # 三个场景按钮
    preset_ok, preset_detail = True, []
    for preset, label in (("weekend", "周末晚高峰"), ("random", "随机热点"), ("workday", "工作日午高峰")):
        s.js(f"document.querySelector('#presetSeg .seg-btn[data-preset=\"{preset}\"]').click()")
        st = jsj(s, "LAB.getState()")
        active = jsj(s, f"document.querySelector('#presetSeg .seg-btn[data-preset=\"{preset}\"]').classList.contains('active')")
        ok = st["preset"] == preset and active
        preset_ok &= ok
        preset_detail.append(f"{preset}:state={st['preset']},active={active},n={jsj(s, 'LAB.getDataset().length')}")
    record("A3.1 三个场景按钮切换", preset_ok, "; ".join(preset_detail))

    # k=2..8 全部经滑块 input 事件跑一遍 + 关键 k 截图
    k_ok, k_detail = True, []
    for k in range(2, 9):
        s.js(f"""(() => {{const el = document.getElementById('kSlider');
            el.value = '{k}'; el.dispatchEvent(new Event('input', {{bubbles: true}}));}})()""")
        st = jsj(s, "LAB.getState()")
        s.js("LAB.finish()")
        met = jsj(s, "LAB.getMetrics()")
        good = st["k"] == k and met["iters"] > 0 and len(met) == 7
        k_ok &= good
        k_detail.append(f"k={k}:iters={met['iters']},sse={met['sse']:.2e},cover={met['coverage'] * 100:.1f}%")
    record("A3.2 滑块 k=2..8 全部可运行", k_ok, "; ".join(k_detail))
    shot(s, "03_k8_final.png")

    # 初始化方式按钮
    s.js("""document.querySelector('#initSeg .seg-btn[data-init="random"]').click()""")
    st = jsj(s, "LAB.getState()")
    rnd_sse = jsj(s, "LAB.getMetrics().sse")
    s.js("""document.querySelector('#initSeg .seg-btn[data-init="kmeans++"]').click()""")
    st2 = jsj(s, "LAB.getState()")
    record("A3.3 初始化方式按钮", st["init"] == "random" and st2["init"] == "kmeans++",
           f"random sse={rnd_sse:.4e}")

    # 播放控制按钮
    s.js("LAB.setK(5); LAB.reset()")
    s.js("document.getElementById('btn-run').click()")
    busy = jsj(s, "LAB.isBusy()")
    s.js("document.getElementById('btn-pause').click()")
    st = jsj(s, "LAB.getState()")
    wait_idle(s, 10)
    s.js("document.getElementById('btn-reset').click()")
    st_reset = jsj(s, "LAB.getState()")
    s.js("document.getElementById('btn-step').click()")
    st_step = jsj(s, "LAB.getState()")
    record("A3.4 运行/暂停/重置/单步按钮",
           busy and st["phase"] == "paused" and st_reset["iteration"] == 0
           and st_step["iteration"] == 1,
           f"run busy={busy} pause={st['phase']} reset iter={st_reset['iteration']} "
           f"step iter={st_step['iteration']}")

    # 速度滑块：快档跑完一轮应明显快于慢档
    def run_round(speed_idx):
        s.js(f"""(() => {{const el = document.getElementById('speedSlider');
            el.value = '{speed_idx}'; el.dispatchEvent(new Event('input', {{bubbles: true}}));
            LAB.setK(2); LAB.reset();}})()""")
        t0 = time.time()
        s.js("document.getElementById('btn-run').click()")
        wait_idle(s, 30)
        return time.time() - t0
    slow = run_round(0)
    fast = run_round(2)
    record("A3.5 速度滑块影响回放时长", fast < slow * 0.6, f"慢={slow:.2f}s 快={fast:.2f}s")
    s.js("""(() => {const el = document.getElementById('speedSlider');
        el.value = '1'; el.dispatchEvent(new Event('input', {bubbles: true}));})()""")

    # 归属连线开关
    s.js("LAB.setK(8); LAB.finish()")
    s.js("document.getElementById('link-toggle').click()")
    checked = jsj(s, "document.getElementById('link-toggle').checked")
    record("A3.6 归属连线开关", checked is True, f"checked={checked}")
    shot(s, "04_links_on.png")

    # 悬停浮层：扫描 canvas 找站点，验证 tooltip 内容
    hover = jsj(s, """(() => {
        const cv = document.getElementById('map-canvas');
        const rect = cv.getBoundingClientRect();
        const tip = document.getElementById('tooltip');
        const tries = [];
        for (let py = 14; py < rect.height - 6; py += 12) {
          for (let px = 10; px < rect.width - 6; px += 12) {
            const cx = rect.left + px, cy = rect.top + py;
            cv.dispatchEvent(new MouseEvent('mousemove',
              {clientX: cx, clientY: cy, bubbles: true}));
            const title = tip.querySelector('.t-title');
            if (tip.classList.contains('show') && title && title.textContent.startsWith('站点 S')) {
              return {found: true, text: tip.textContent.trim().replace(/\\s+/g, ' '),
                      visited: tries.length};
            }
            tries.push(1);
          }
        }
        return {found: false, text: '', visited: tries.length};
    })()""")
    record("A3.7 悬停站点显示浮层", hover["found"] and "订单量" in hover["text"],
           f"found={hover['found']} text={hover['text'][:90]!r}")
    # 悬停需求点（先清空，再扫）
    point_hover = jsj(s, """(() => {
        const cv = document.getElementById('map-canvas');
        const rect = cv.getBoundingClientRect();
        const tip = document.getElementById('tooltip');
        cv.dispatchEvent(new MouseEvent('mousemove', {clientX: 2, clientY: 2, bubbles: true}));
        for (let py = 2; py < rect.height - 1; py += 4) {
          for (let px = 1; px < rect.width - 1; px += 4) {
            const cx = rect.left + px, cy = rect.top + py;
            cv.dispatchEvent(new MouseEvent('mousemove',
              {clientX: cx, clientY: cy, bubbles: true}));
            if (tip.classList.contains('show') && tip.textContent.includes('需求点')) {
              return {found: true, text: tip.textContent.trim().replace(/\\s+/g, ' ')};
            }
          }
        }
        return {found: false, text: ''};
    })()""")
    record("A3.8 悬停需求点显示浮层", point_hover["found"] and "坐标" in point_hover["text"],
           f"found={point_hover['found']} text={point_hover['text'][:90]!r}")
    errs = jsj(s, "window.__QA_ERRORS__ || []")
    record("A3.9 交互期间无控制台错误", errs == [], f"errors={errs}")

    # 键盘可达性：主按钮为原生 <button>（Tab 可聚焦、Enter/Space 原生激活）。
    # 无头 Firefox 的 document.hasFocus() 恒为 False，无法投递"可信"键盘激活，
    # 因此这里验证可聚焦性与原生语义；真实键盘激活需人工在桌面浏览器确认。
    kb = jsj(s, """(() => {
        const ids = ['btn-run','btn-pause','btn-step','btn-reset','btn-compare','btn-reseed'];
        const out = ids.map(id => {
          const el = document.getElementById(id);
          const focusable = (() => { el.focus();
            return document.activeElement === el; })();
          return {id, tag: el.tagName, type: el.getAttribute('type'),
                  tabIndex: el.tabIndex, focusable};
        });
        const segs = Array.from(document.querySelectorAll('.seg-btn'))
          .map(b => ({tag: b.tagName, type: b.getAttribute('type'),
                      pressed: b.getAttribute('aria-pressed')}));
        const sliders = Array.from(document.querySelectorAll('input[type=range]'))
          .map(i => ({id: i.id, aria: i.getAttribute('aria-label')}));
        return {out, segs, sliders, hasFocus: document.hasFocus()};
    })()""")
    kb_ok = (all(b["tag"] == "BUTTON" and (b["type"] in (None, "button"))
                 and (b["focusable"] or b["id"] == "btn-pause")
                 for b in kb["out"])
             and all(b["tag"] == "BUTTON" and b["pressed"] in ("true", "false")
                     for b in kb["segs"])
             and all(s2["aria"] for s2 in kb["sliders"]))
    record("A3.10 主按钮/分段按钮为可聚焦原生 button、滑块有 aria-label", kb_ok,
           f"buttons={[(b['id'], b['tag'], b['focusable']) for b in kb['out']]}"
           f"hasFocus={kb['hasFocus']}（无头环境 hasFocus 恒 False，"
           f"Enter/Space 激活需人工桌面验证；站点未拦截键盘事件）")
    s.js("LAB.reset()")

    # A3.12 播放中切换参数：应取消在途动画（真实缺陷回归测试）
    race = json.loads(s.js("""(() => {
        LAB.setPreset('workday', 20261208); LAB.setK(5); LAB.setInit('kmeans++');
        LAB.reset();
        const sp = document.getElementById('speedSlider');
        sp.value = '2'; sp.dispatchEvent(new Event('input', {bubbles: true}));
        window.__QA_ERRORS__.length = 0;
        document.getElementById('btn-run').click();
        return JSON.stringify({started: LAB.isBusy()});
    })()"""))
    try:
        s.wait_js("LAB.getState().iteration >= 9", timeout=25)
    except (TimeoutError, RuntimeError):
        pass
    s.js("""(() => {const el = document.getElementById('kSlider');
        el.value = '8';
        el.dispatchEvent(new Event('input', {bubbles: true}));})()""")
    time.sleep(2.0)
    after = jsj(s, """(() => ({
        errs: window.__QA_ERRORS__ || [],
        busy: LAB.isBusy(),
        st: LAB.getState(),
        label: document.getElementById('iterLabel').textContent,
    }))()""")
    race_ok = (after["busy"] is False and after["errs"] == []
               and after["st"]["iteration"] == 0)
    record("A3.12 播放中切换 k 应取消在途动画、无控制台错误、isBusy 不卡死", race_ok,
           f"切换后: busy={after['busy']} iteration={after['st']['iteration']} "
           f"label={after['label']!r} errs={after['errs']}"
           f"（若失败：参数变更未 cancelAnimationFrame，旧动画用新 history 越界 -> TypeError，"
           f"anim.active 卡在 true）")
    shot(s, "07_race_switch_k.png")
    s.js("LAB.finish()")

    # 重置后指标回落 + 画布尺寸/DPR
    canvas = jsj(s, """(() => {const c = document.getElementById('map-canvas');
        const r = c.getBoundingClientRect();
        return {cssW: r.width, cssH: r.height, w: c.width, h: c.height,
                dpr: window.devicePixelRatio};})()""")
    record("A3.11 Canvas 尺寸/DPR 自适应",
           canvas["cssW"] > 300 and canvas["cssH"] > 200
           and abs(canvas["w"] - canvas["cssW"] * min(canvas["dpr"], 2.5)) <= 2,
           f"{canvas}")


# ---------------------------------------------------------------------------
# A4. 响应式布局
# ---------------------------------------------------------------------------
LAYOUT_SELECTORS = ["header.topbar", "section.main-grid", "#map-card", "#metrics",
                    ".side", "section.charts-grid", "section.algo-grid", "footer"]


def test_layout(s) -> None:
    new_page(s, "?seed=20261208&noplay=1")
    s.js("LAB.setK(5); LAB.finish()")
    layout_ok = True
    details = []
    for width, height in ((1600, 1100), (1440, 900), (1000, 900), (768, 900), (390, 844)):
        s.set_viewport(width, height)
        time.sleep(0.5)  # 等 ResizeObserver + 120ms 图表重排
        info = jsj(s, """(() => {
            const iw = innerWidth;
            const over = [];
            const inScrollBox = el => {
              for (let p = el.parentElement; p; p = p.parentElement) {
                const cs = getComputedStyle(p);
                if (cs.overflowX !== 'visible') return true;
              }
              return false;
            };
            document.querySelectorAll('body *').forEach(el => {
              const r = el.getBoundingClientRect();
              if (r.width > 0 && r.height > 0 && (r.right > iw + 2 || r.left < -2)) {
                const cs = getComputedStyle(el);
                if (cs.position === 'fixed') return;
                if (inScrollBox(el)) return;  // 滚动容器内的内容不算页面横向溢出
                over.push((el.id ? '#' + el.id : el.tagName + '.' + (el.className || '')
                  .toString().split(' ')[0]));
              }
            });
            const box = sel => {
              const el = document.querySelector(sel);
              if (!el) return null;
              const r = el.getBoundingClientRect();
              return {x: Math.round(r.left), y: Math.round(r.top),
                      w: Math.round(r.width), h: Math.round(r.height),
                      right: Math.round(r.right)};
            };
            return {iw, sw: document.documentElement.scrollWidth,
                    bw: document.body.scrollWidth,
                    main: box('section.main-grid'), map: box('#map-card'),
                    side: box('.side'), charts: box('section.charts-grid'),
                    overflow: over.slice(0, 8), overCount: over.length};
        })()""")
        no_hscroll = info["sw"] <= info["iw"] + 1 and info["overCount"] == 0
        # 主区不重叠：单栏时 map 在 side 上方；双栏时 map 在 side 左侧
        map_b, side_b = info["map"], info["side"]
        if map_b and side_b:
            single_col = side_b["y"] >= map_b["y"] + map_b["h"] - 2
            two_col = side_b["x"] >= map_b["x"] + map_b["w"] - 2
            no_overlap = single_col or two_col
        else:
            no_overlap = False
        # 390 宽下控制按钮仍可操作（可见且尺寸>30px）
        if width == 390:
            usable = jsj(s, """(() => {
                const ids = ['btn-run','btn-pause','btn-step','btn-reset','kSlider','btn-reseed'];
                return ids.map(id => {const el = document.getElementById(id);
                  const r = el.getBoundingClientRect();
                  return {id, w: Math.round(r.width), h: Math.round(r.height),
                          visible: r.width > 0 && r.height > 0 &&
                                   getComputedStyle(el).visibility !== 'hidden'};});
            })()""")
            small = [u for u in usable if not (u["visible"] and u["w"] >= 20 and u["h"] >= 16)]
            no_hscroll = no_hscroll and not small
            details.append(f"{width}: 控件不可用={small}")
        layout_ok &= no_hscroll and no_overlap
        details.append(f"{width}×{height}: scrollWidth={info['sw']}/{info['iw']}, "
                       f"overflow={info['overCount']}{info['overflow'][:3]}, "
                       f"map=({map_b['x']},{map_b['y']},{map_b['w']}×{map_b['h']}), "
                       f"side=({side_b['x']},{side_b['y']})")
    record("A4.1 5 档宽度无横向溢出/无元素越界/主区不重叠", layout_ok, " || ".join(details))

    # 关键宽度截图
    s.set_viewport(1600, 1100)
    time.sleep(0.6)
    s.js("LAB.setK(5); LAB.finish()")
    shot(s, "05_layout_1600.png")
    s.set_viewport(390, 844)
    time.sleep(0.6)
    shot(s, "06_layout_390.png")
    s.set_viewport(1600, 1100)
    time.sleep(0.4)


# ---------------------------------------------------------------------------
# A6. 性能
# ---------------------------------------------------------------------------
def test_performance(s) -> None:
    new_page(s, "?seed=20261208&noplay=1")
    cold = jsj(s, "performance.now()")
    record("A6.1 页面冷启动（navigation→LAB 就绪）", cold < 500,
           f"{cold:.1f} ms（SPEC < 500ms）")

    perf = jsj(s, """(() => {
        const ds = LAB.getDataset();
        const out = {};
        // 纯算法耗时：k=8，取 20 次平均（performance.now 分辨率约 1ms）
        let t0 = performance.now();
        for (let i = 0; i < 20; i++) LAB._kmeans(ds, 8, 'kmeans++', 20261208 + i);
        out.k8avg = (performance.now() - t0) / 20;
        // finish（含 ensureResult/渲染）冷路径
        LAB.setK(8);
        t0 = performance.now();
        LAB.finish();
        out.finishK8 = performance.now() - t0;
        // setK 冷路径（含 33 次重复计时校准）
        t0 = performance.now();
        LAB.setK(5);
        out.setK5 = performance.now() - t0;
        return out;
    })()""")
    record("A6.2 k=8 单次 K-means 纯计算 < 20ms", perf["k8avg"] < 20,
           f"avg={perf['k8avg']:.3f} ms")
    record("A6.3 finish(k=8) 同步耗时 < 50ms", perf["finishK8"] < 50,
           f"{perf['finishK8']:.2f} ms")
    record("A6.4 setK 冷路径（含重复校准）< 100ms", perf["setK5"] < 100,
           f"{perf['setK5']:.2f} ms")
    cmp = json.loads(s.js("""(async () => {
        const t0 = performance.now();
        await LAB.runComparison(30);
        return JSON.stringify({ms: performance.now() - t0});
    })()""", await_promise=True))
    record("A6.5 runComparison(30) 耗时", cmp["ms"] < 2000,
           f"{cmp['ms']:.1f} ms（60 次 K-means + 绘图）")
    mem = jsj(s, "performance.memory ? performance.memory.usedJSHeapSize : null")
    record("A6.6 内存占用（参考）", True,
           f"{'n/a（Firefox 未暴露 performance.memory）' if mem is None else f'{mem / 1e6:.1f} MB'}")
    errs = jsj(s, "window.__QA_ERRORS__ || []")
    record("A6.7 性能测试期间无控制台错误", errs == [], f"errors={errs}")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="跳过响应式布局与截图")
    args = parser.parse_args()
    t_start = time.time()
    if not INDEX.exists():
        print("找不到 index.html", file=sys.stderr)
        return 2

    with BidiSession(1600, 1100) as s:
        install_error_capture(s)
        try:
            test_boot(s)
            test_api(s)
            test_metrics_and_algorithm(s)
            test_interactions(s)
            test_performance(s)
            if not args.quick:
                test_layout(s)
        except Exception as exc:  # noqa: BLE001
            record("EXCEPTION", False, f"{type(exc).__name__}: {exc}")
            import traceback
            traceback.print_exc()

    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    print("\n" + "=" * 78)
    print(f"QA 网站测试：{passed}/{len(RESULTS)} 通过，{len(failed)} 失败 "
          f"（耗时 {time.time() - t_start:.1f}s，截图 {SHOT_COUNT} 张）")
    if failed:
        print("失败项：")
        for r in failed:
            print(f"  - {r['id']}: {r['detail']}")
    print("=" * 78)
    summary = {"passed": passed, "total": len(RESULTS), "failed": failed,
               "results": RESULTS, "screenshots": SHOT_COUNT}
    (ROOT / "qa" / "site_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
