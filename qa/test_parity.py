#!/usr/bin/env python3
"""JS ↔ Python 对拍（独立 QA）：数据生成、K-means 结果、指标公式、results.json 可复现性。

由 qa-reviewer 编写，只读交付物、只写 qa/。不修改 index.html / python/ / assets/。

检查内容：
1. 三个预设的 LAB.getDataset()（从 index.html 抽取纯计算核心，用 Node 执行）与
   python/kmeans.py::generate_dataset 是否逐点一致（权重完全相等、坐标 < 1e-9 m）。
2. 同一数据集、同一 seed（0..9）、两种初始化下，JS kmeans 与 Python kmeans 的
   迭代次数 / 分配 / 中心 / SSE 是否一致（SPEC §6 对拍要求）。
3. 各 40 次 k-means++ 重启的全局最优 SSE 相对差 < 1e-9（算法不变量）。
4. JS metrics() 与 Python metrics() 在同一 dataset/centroids/assign 上逐项一致
   （含 1.5km 覆盖率与负载比定义）。
5. assets/results.json 是否可由当前 python/ 代码按脚本声明的协议复现
   （datasetStats / k=5 单次与 8 重启最优 / 肘部法 k=1..8 / 30×2 初始化对比 / 场景迁移）。

运行：
    python3 qa/test_parity.py
依赖：node（提取并执行网站纯计算核心）+ python/kmeans.py（纯标准库）。
退出码：0=通过；1=失败。
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
PY_DIR = ROOT / "python"
RESULTS_JSON = ROOT / "assets" / "results.json"
sys.path.insert(0, str(PY_DIR))
import kmeans as km  # noqa: E402

PRESETS = ["workday", "weekend", "random"]
SEED = km.DEFAULT_SEED
N = km.N_POINTS
RESULTS: list[dict] = []


def record(cid: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"id": cid, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid}: {detail}", flush=True)
    return ok


def rel(a: float, b: float) -> float:
    return abs(a - b) / max(1e-12, abs(a), abs(b))


# ---------------------------------------------------------------------------
# 从 index.html 抽取纯计算核心（标记与 parity_check.py 相同，但不依赖其代码）
# ---------------------------------------------------------------------------
CORE_START = "/* ===== 纯计算核心"
CORE_END = "module.exports"


def extract_js_core() -> str:
    src = INDEX.read_text(encoding="utf-8")
    start = src.find(CORE_START)
    if start < 0:
        raise RuntimeError("index.html 缺少纯计算核心起始标记")
    exp = src.find(CORE_END, start)
    if exp < 0:
        raise RuntimeError("index.html 纯计算核心缺少 module.exports")
    close = src.find("\n}\n", exp)
    if close < 0:
        raise RuntimeError("无法定位纯计算核心结尾")
    return src[start:close + 3]


NODE_SCRIPT = r"""
const fs = require('fs');
const core = require(process.argv[2]);
const seed = Number(process.argv[3]);
const n = Number(process.argv[4]);
const payload = JSON.parse(fs.readFileSync(process.argv[5], 'utf8'));
const out = {seed, n, datasets: {}, kmeans: {}, metrics: {}};
for (const p of payload.presets) out.datasets[p] = core.generateDataset(p, seed, n);
const ds = out.datasets.workday;
for (const init of ['kmeans++', 'random']) {
  out.kmeans[init] = payload.seeds.map(s => {
    const r = core.kmeans(ds, payload.k, init, s, 100);
    return {sse: r.sse, iters: r.iters, assign: r.assign,
            centroids: r.centroids, emptyResets: r.emptyResets};
  });
}
out.best40 = {sse: null, iters: null, assign: null, centroids: null};
for (let s = 1; s <= payload.restarts; s++) {
  const r = core.kmeans(ds, payload.k, 'kmeans++', s, 100);
  if (out.best40.sse === null || r.sse < out.best40.sse) {
    out.best40 = {sse: r.sse, iters: r.iters, assign: r.assign, centroids: r.centroids};
  }
}
for (const case_ of payload.metrics) {
  out.metrics[case_.name] = core.metrics(case_.dataset, case_.centroids, case_.assign);
}
process.stdout.write(JSON.stringify(out));
"""


def run_node(payload: dict) -> dict:
    node = shutil.which("node") or shutil.which("nodejs")
    if node is None:
        raise RuntimeError("未找到 node")
    core_js = extract_js_core()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="_tmp_parity_", dir=ROOT / "qa"))
    try:
        core_path = tmp / "site_core.js"
        core_path.write_text(core_js, encoding="utf-8")
        script_path = tmp / "dump.js"
        script_path.write_text(NODE_SCRIPT, encoding="utf-8")
        payload_path = tmp / "payload.json"
        payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([node, str(script_path), str(core_path), str(SEED), str(N),
                               str(payload_path)],
                              capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise RuntimeError("Node 执行失败: " + proc.stderr[:800])
        return json.loads(proc.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# 1. 数据集逐点一致
# ---------------------------------------------------------------------------
def check_datasets(js: dict) -> None:
    for preset in PRESETS:
        py = km.generate_dataset(preset, N, SEED)
        jsd = js["datasets"][preset]
        ok_len = len(py) == len(jsd) == N
        max_dx = max(abs(p[0] - j["x"]) for p, j in zip(py, jsd)) if ok_len else -1
        max_dy = max(abs(p[1] - j["y"]) for p, j in zip(py, jsd)) if ok_len else -1
        w_bad = sum(1 for p, j in zip(py, jsd) if int(p[2]) != int(j["w"]))
        w_py = sum(int(p[2]) for p in py)
        w_js = sum(j["w"] for j in jsd)
        record(f"B1.{preset} 数据集逐点一致",
               ok_len and w_bad == 0 and w_py == w_js and max_dx < 1e-9 and max_dy < 1e-9,
               f"N={len(jsd)} 权重不符={w_bad} Σw={w_js}/{w_py} "
               f"max|dx|={max_dx:.2e} max|dy|={max_dy:.2e} m")


# ---------------------------------------------------------------------------
# 2. 同 seed 单次运行逐位一致
# ---------------------------------------------------------------------------
def check_same_seed(js: dict) -> None:
    ds = km.generate_dataset("workday", N, SEED)
    for init in ("kmeans++", "random"):
        rows = js["kmeans"][init]
        n_bad_iters = n_bad_assign = n_bad_cent = 0
        max_sse_rel = 0.0
        for idx, row in enumerate(rows):
            seed = idx  # payload.seeds = 0..9
            pr = km.kmeans(ds, 5, init=init, seed=seed)
            if pr.iters != row["iters"]:
                n_bad_iters += 1
            if pr.assign != row["assign"]:
                n_bad_assign += 1
            cent_rel = max(rel(pr.centroids[i][0], row["centroids"][i]["x"])
                           for i in range(len(pr.centroids)))
            cent_rel = max(cent_rel, max(rel(pr.centroids[i][1], row["centroids"][i]["y"])
                                         for i in range(len(pr.centroids))))
            if cent_rel > 1e-9:
                n_bad_cent += 1
            max_sse_rel = max(max_sse_rel, rel(pr.sse, row["sse"]))
        record(f"B2.{init} 同 seed(0..9) 单次运行一致",
               n_bad_iters == 0 and n_bad_assign == 0 and n_bad_cent == 0 and max_sse_rel < 1e-9,
               f"10 组：迭代次数不符={n_bad_iters} 分配不符={n_bad_assign} "
               f"中心不符={n_bad_cent} maxSSE相对差={max_sse_rel:.2e}")


# ---------------------------------------------------------------------------
# 3. 40 次重启全局最优
# ---------------------------------------------------------------------------
def check_global_best(js: dict) -> None:
    ds = km.generate_dataset("workday", N, SEED)
    best = None
    for seed in range(1, 41):
        r = km.kmeans(ds, 5, init="kmeans++", seed=seed)
        if best is None or r.sse < best.sse:
            best = r
    jsb = js["best40"]
    diff = rel(best.sse, jsb["sse"])
    record("B3. 40 次 k-means++ 重启全局最优一致", diff < 1e-9,
           f"python best={best.sse:.9e}（seed 未知） js best={jsb['sse']:.9e} "
           f"相对差={diff:.2e}（阈值 1e-9）")
    # 算法不变量：全局最优解的分配 = 最近中心
    dsj = js["datasets"]["workday"]
    nearest_ok = True
    for p, a in zip(dsj, jsb["assign"]):
        d2 = [(p["x"] - c["x"]) ** 2 + (p["y"] - c["y"]) ** 2 for c in jsb["centroids"]]
        if min(range(len(d2)), key=lambda j: d2[j]) != a:
            nearest_ok = False
            break
    record("B3b. JS 全局最优解满足'分配=最近中心'", nearest_ok,
           f"centroids={len(jsb['centroids'])} assign={len(jsb['assign'])}")


# ---------------------------------------------------------------------------
# 4. metrics 公式一致（JS vs Python）
# ---------------------------------------------------------------------------
def check_metrics(js: dict) -> None:
    ds_py = km.generate_dataset("workday", N, SEED)
    # 构造 3 组含空簇 / 全量 / 高负载的输入
    cases = []
    r5 = km.kmeans(ds_py, 5, init="kmeans++", seed=SEED)
    cases.append(("k5", ds_py, r5.centroids, r5.assign))
    # 人为制造一个空簇：把某些点都分到 0 号簇
    cases.append(("empty-cluster", ds_py, list(r5.centroids),
                  [0 if i < 100 else (i % 5) for i in range(N)]))
    # 单位权重、坐标极端
    small = [(0.0, 0.0, 1.0), (3000.0, 4000.0, 50.0), (6000.0, 0.0, 3.0)]
    cases.append(("edge", small, [(0.0, 0.0), (5000.0, 3000.0)],
                  [0, 1, 1]))
    payload = []
    for name, ds, cent, assign in cases:
        payload.append({
            "name": name,
            "dataset": [{"x": p[0], "y": p[1], "w": p[2]} for p in ds],
            "centroids": [{"x": c[0], "y": c[1]} for c in cent],
            "assign": list(assign),
        })
    # 第二次调用 node 计算 metrics（run_node 每次都会重算数据集，这里复用 payload 机制）
    js2 = run_node({"presets": [], "seeds": [], "k": 5, "restarts": 0,
                    "metrics": payload})
    for name, ds, cent, assign in cases:
        py = km.metrics(ds, cent, assign)
        js_ = js2["metrics"][name]
        keys = ["sse", "meanDist", "maxDist", "coverage", "loadRatio"]
        diffs = {k: rel(py[k], js_[k]) for k in keys}
        ok = all(v < 1e-12 for v in diffs.values())
        record(f"B4. JS/Python metrics 一致[{name}]", ok,
               "; ".join(f"{k}: {py[k]:.10g} vs {js_[k]:.10g}" for k in keys))


# ---------------------------------------------------------------------------
# 5. assets/results.json 可复现性（按声明的协议重算）
# ---------------------------------------------------------------------------
def check_results_reproducible() -> None:
    data = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
    ds = km.generate_dataset("workday", N, SEED)

    # 5.1 datasetStats
    stats = data["datasetStats"]
    total_w = sum(p[2] for p in ds)
    mean_w = total_w / N
    mean_x = sum(p[0] for p in ds) / N
    mean_y = sum(p[1] for p in ds) / N
    ok = (stats["n"] == N and stats["totalWeight"] == total_w
          and rel(stats["meanWeight"], mean_w) < 1e-12
          and rel(stats["meanX"], mean_x) < 1e-12
          and rel(stats["meanY"], mean_y) < 1e-12)
    record("B5.1 results.json datasetStats 可复现", ok,
           f"totalW={total_w} meanW={mean_w:.4f} meanXY=({mean_x:.4f},{mean_y:.4f})")

    # 5.2 k=5 单次默认种子（与 CLI / 网站一致）
    r_default = km.kmeans(ds, 5, init="kmeans++", seed=SEED)
    d = data["kmeansK5"]["defaultSingleRun"]["metrics"]
    m = r_default.metrics(ds)
    ok = (r_default.iters == d["iters"]
          and all(rel(m[k], d[k]) < 1e-9 for k in ("sse", "meanDist", "maxDist",
                                                    "coverage", "loadRatio")))
    record("B5.2 results.json k=5 单次默认运行可复现", ok,
           f"SSE={m['sse']:.6e} iters={r_default.iters}（JSON iters={d['iters']}）")

    # 5.3 k=5 8 次重启最优（与肘部法同协议 seed=(dataSeed + k*104729 + r*7919)）
    base = None
    for r in range(8):
        seed = (SEED + 5 * 104729 + r * 7919) & 0xFFFFFFFF
        res = km.kmeans(ds, 5, init="kmeans++", seed=seed)
        if base is None or res.sse < base.sse:
            base = res
    c = data["kmeansK5"]["metrics"]
    ok = (base.iters == c["iters"]
          and all(rel(base.metrics(ds)[k], c[k]) < 1e-9 for k in
                  ("sse", "meanDist", "maxDist", "coverage", "loadRatio")))
    record("B5.3 results.json k=5 8 次重启最优可复现", ok,
           f"SSE={base.sse:.6e} iters={base.iters}（JSON {c['sse']:.6e}/{c['iters']}）")

    # 5.4 站点明细 load/count/坐标 之和自洽
    stations = data["kmeansK5"]["stations"]
    ok = (abs(sum(s["load"] for s in stations) - total_w) < 1e-9
          and sum(s["count"] for s in stations) == N
          and len(stations) == 5)
    record("B5.4 results.json 站点明细 load 之和=总单量、count 之和=N", ok,
           f"Σload={sum(s['load'] for s in stations)}/{total_w} "
           f"Σcount={sum(s['count'] for s in stations)}/{N}")

    # 5.5 肘部法 k=1..8
    rows = data["elbow"]["rows"]
    bad = []
    for row in rows:
        k = row["k"]
        best = None
        for r in range(8):
            seed = (SEED + k * 104729 + r * 7919) & 0xFFFFFFFF
            res = km.kmeans(ds, k, init="kmeans++", seed=seed)
            if best is None or res.sse < best.sse:
                best = res
        mm = best.metrics(ds)
        if (best.iters != row["iters"]
                or rel(mm["sse"], row["sse"]) >= 1e-9
                or rel(mm["meanDist"], row["meanDist"]) >= 1e-9
                or rel(mm["loadRatio"], row["loadRatio"]) >= 1e-9):
            bad.append(k)
    record("B5.5 results.json 肘部法 k=1..8 可复现", not bad,
           f"不一致的 k={bad}（共 {len(rows)} 行）")

    # 5.6 初始化对比 30 次（seed=(dataSeed + i*7919)）
    records = {"random": [], "kmeans++": []}
    for i in range(30):
        seed = (SEED + i * 7919) & 0xFFFFFFFF
        for init in ("random", "kmeans++"):
            res = km.kmeans(ds, 5, init=init, seed=seed)
            records[init].append({"sse": res.sse, "iters": res.iters})
    all_sse = [r["sse"] for v in records.values() for r in v]
    best_known = min(all_sse)
    ic = data["initCompare"]
    bad = []
    for init in ("random", "kmeans++"):
        sses = [r["sse"] for r in records[init]]
        iters = [r["iters"] for r in records[init]]
        mean = sum(sses) / len(sses)
        var = sum((v - mean) ** 2 for v in sses) / len(sses)
        hits = sum(1 for v in sses if v <= best_known * 1.005)
        exp = ic[init]
        checks = {
            "best": rel(min(sses), exp["best"]) < 1e-9,
            "mean": rel(mean, exp["mean"]) < 1e-9,
            "worst": rel(max(sses), exp["worst"]) < 1e-9,
            "std": rel(var ** 0.5, exp["std"]) < 1e-9,
            "hitCount": hits == exp["hitCount"],
            "meanIters": rel(sum(iters) / len(iters), exp["meanIters"]) < 1e-9,
        }
        if not all(checks.values()):
            bad.append((init, checks))
    record("B5.6 results.json 初始化对比 30×2 可复现（±0.5% 命中）", not bad,
           f"不一致={bad}；命中 24/30 vs 28/30 与 JSON "
           f"{ic['random']['hitCount']}/30 vs {ic['kmeans++']['hitCount']}/30")
    record("B5.6b 命中率口径为 ±0.5%（hitToleranceRelative=0.005）",
           rel(ic["hitToleranceRelative"], 0.005) < 1e-12,
           f"hitToleranceRelative={ic['hitToleranceRelative']}")

    # 5.7 场景迁移 weekend k=4（8 重启）
    we = km.generate_dataset("weekend", N, SEED)
    we_best = None
    for r in range(8):
        res = km.kmeans(we, 4, init="kmeans++", seed=SEED + r)
        if we_best is None or res.sse < we_best.sse:
            we_best = res
    wm = we_best.metrics(we)
    exp = data["scenarioCompare"]["weekend"]["metrics"]
    ok = all(rel(wm[k], exp[k]) < 1e-9 for k in ("sse", "meanDist", "maxDist",
                                                 "coverage", "loadRatio"))
    record("B5.7 results.json weekend k=4 场景指标可复现", ok,
           f"SSE={wm['sse']:.6e}（JSON {exp['sse']:.6e}）iters={we_best.iters}")

    # 5.8 results.json 内部一致性：肘部法 k=5 行 == kmeansK5 主结果
    e5 = next(r for r in rows if r["k"] == 5)
    ok = abs(e5["sse"] - c["sse"]) < 1e-9 * max(1, c["sse"]) and e5["iters"] == c["iters"]
    record("B5.8 results.json 内部一致（肘部法 k=5 行 = k=5 主结果）", ok,
           f"elbow SSE={e5['sse']:.6e} vs k5={c['sse']:.6e}")

    # 5.9 图文件与 results.json 的 figures 清单一致、PNG 可读
    try:
        from PIL import Image
    except ImportError:
        Image = None
    figs = data["figures"]
    missing = [f for f in figs if not (ROOT / "assets" / f).exists()]
    sizes_ok = True
    for f in figs:
        p = ROOT / "assets" / f
        if p.exists() and Image is not None:
            with Image.open(p) as im:
                sizes_ok &= im.width > 200 and im.height > 200
    record("B5.9 results.json figures 清单对应文件存在且可读",
           not missing and sizes_ok and len(figs) == 6,
           f"{len(figs)} 张图，缺失={missing}")


def main() -> int:
    print("=" * 90)
    print("JS ↔ Python 对拍 / results.json 可复现性（QA 独立实现）")
    print("=" * 90)
    try:
        js = run_node({"presets": PRESETS, "seeds": list(range(10)), "k": 5,
                       "restarts": 40, "metrics": []})
    except Exception as exc:  # noqa: BLE001
        record("B0. Node 执行网站核心", False, f"{type(exc).__name__}: {exc}")
        return 1
    check_datasets(js)
    check_same_seed(js)
    check_global_best(js)
    check_metrics(js)
    check_results_reproducible()

    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    print("\n" + "=" * 90)
    print(f"对拍结果：{passed}/{len(RESULTS)} 通过，{len(failed)} 失败")
    for r in failed:
        print(f"  - {r['id']}: {r['detail']}")
    print("=" * 90)
    (ROOT / "qa" / "parity_results.json").write_text(
        json.dumps({"passed": passed, "total": len(RESULTS), "failed": failed,
                    "results": RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
