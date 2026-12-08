#!/usr/bin/env python3
"""JS / Python 数据一致性校验（对拍脚本）。

背景：网站（``index.html``）与 ``python/kmeans.py`` 必须按 SPEC §2.2 生成
同一份需求点数据。本脚本从 ``index.html`` 中抽出"纯计算核心"（不修改网站），
用 Node 运行其中的 ``generateDataset`` / ``getHotspots``，再与 Python 侧
``kmeans.generate_dataset`` / ``kmeans.hotspots_for`` 逐点比对：

- 权重 ``w``：必须**完全相等**（整数，逐点比较）；
- 坐标 ``x/y``：允许浮点末位差异（两侧 libm 的 log/cos/sin 实现不同），
  默认容差 ``1e-9 m``；
- ``random`` 预设的热点参数（x/y/sigma/share）同样比对。

运行方式
--------
    python3 python/parity_check.py                 # 默认 seed=20261208, N=240
    python3 python/parity_check.py --seed 12345     # 指定种子
    python3 python/parity_check.py --n 240 --tol 1e-9

依赖：Python 侧零依赖；Node.js（用于执行网站 JS 核心）。找不到 Node 时
以返回码 2 退出并说明原因（不视为数据不一致）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
PRESETS = ["workday", "weekend", "random"]

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kmeans as km  # noqa: E402

#: 网站核心段起止标记（见 index.html 内注释）
CORE_START = "/* ===== 纯计算核心"
CORE_END = "module.exports"

NODE_DUMP = r"""
const core = require(process.argv[2]);
const seed = Number(process.argv[3]);
const n = Number(process.argv[4]);
const presets = JSON.parse(process.argv[5]);
const k = Number(process.argv[6]);
const nSeeds = Number(process.argv[7]);
const out = { datasets: {}, hotspots: {}, kmeans: {} };
for (const p of presets) {
  const ds = core.generateDataset(p, seed, n);
  out.datasets[p] = ds;
  out.hotspots[p] = core.getHotspots(p, seed);
  out.kmeans[p] = {};
  for (const init of ['kmeans++', 'random']) {
    out.kmeans[p][init] = {};
    for (let s = 0; s < nSeeds; s++) {
      const sd = (seed + s) >>> 0;
      const r = core.kmeans(ds, k, init, sd, 100);
      out.kmeans[p][init][String(sd)] = {
        sse: r.sse, iters: r.iters, assign: r.assign,
        centroids: r.centroids.map(c => [c.x, c.y])
      };
    }
  }
}
// 实验协议对拍：网站肘部法（8 个 k × 8 重启）与 runComparison（30 次 × 2 初始化）
const ds = out.datasets[presets[0]];
const elbow = [];
for (let k = 1; k <= 8; k++) {
  let best = Infinity, bestMean = 0;
  for (let run = 0; run < 8; run++) {
    const r = core.kmeans(ds, k, 'kmeans++', (seed + k * 104729 + run * 7919) >>> 0, 100);
    if (r.sse < best) { best = r.sse; bestMean = r.metrics.meanDist; }
  }
  elbow.push({ k: k, sse: best, meanDist: bestMean });
}
const rs = [], ps = [];
for (let i = 0; i < 30; i++) {
  const sd = (seed + i * 7919) >>> 0;
  rs.push(core.kmeans(ds, 5, 'random', sd, 100).sse);
  ps.push(core.kmeans(ds, 5, 'kmeans++', sd, 100).sse);
}
const bestAll = Math.min.apply(null, rs.concat(ps));
const stat = arr => {
  const best = Math.min.apply(null, arr), worst = Math.max.apply(null, arr);
  const mean = arr.reduce((a, b) => a + b, 0) / arr.length;
  const varr = arr.reduce((a, b) => a + (b - mean) * (b - mean), 0) / arr.length;
  return { best: best, mean: mean, worst: worst, std: Math.sqrt(varr),
           hit: arr.filter(v => v <= bestAll * 1.005).length };
};
out.elbow = elbow;
out.compare = { random: stat(rs), pp: stat(ps), bestAll: bestAll };
process.stdout.write(JSON.stringify({ seed: seed, n: n, data: out }));
"""


def extract_js_core(index_html: str) -> str:
    """从 index.html 抽出可被 Node require 的纯计算核心（含 module.exports）。"""
    start = index_html.find(CORE_START)
    if start < 0:
        raise RuntimeError("未找到网站核心段起始标记，index.html 结构可能已变化")
    export_pos = index_html.find(CORE_END, start)
    if export_pos < 0:
        raise RuntimeError("未找到 module.exports，index.html 结构可能已变化")
    # module.exports 对象结束后紧跟一个 "}"（if 块收尾）
    close = index_html.find("\n}\n", export_pos)
    if close < 0:
        raise RuntimeError("无法定位网站核心段结尾")
    return index_html[start:close + 3]


def run_js(seed: int, n: int, presets: list[str], k: int = 5,
           n_seeds: int = 10) -> dict:
    """用 Node 执行网站核心，返回 JS 侧数据集、热点与 K-means 结果。"""
    node = shutil.which("node") or shutil.which("nodejs")
    if node is None:
        raise FileNotFoundError("未找到 node/nodejs，无法执行网站 JS 核心")
    index_html = INDEX.read_text(encoding="utf-8")
    core_js = extract_js_core(index_html)
    with tempfile.TemporaryDirectory(prefix="kmeans_parity_") as tmp:
        core_path = Path(tmp) / "site_core.js"
        core_path.write_text(core_js, encoding="utf-8")
        dump_path = Path(tmp) / "dump.js"
        dump_path.write_text(NODE_DUMP, encoding="utf-8")
        proc = subprocess.run(
            [node, str(dump_path), str(core_path), str(seed), str(n),
             json.dumps(presets, ensure_ascii=False), str(k), str(n_seeds)],
            capture_output=True, text=True, timeout=120,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"Node 执行网站核心失败：{proc.stderr.strip()[:500]}")
    return json.loads(proc.stdout)["data"]


def compare(seed: int, n: int, tol: float, k: int = 5,
            n_seeds: int = 10, sse_tol: float = 1e-9,
            centroid_tol: float = 1e-6) -> int:
    """逐点比对数据集并比对 K-means 结果；返回退出码（0=一致，1=不一致）。"""
    js = run_js(seed, n, PRESETS, k=k, n_seeds=n_seeds)
    failures = 0
    print(f"JS/Python 数据一致性校验  seed={seed}  N={n}  坐标容差={tol:g} m")
    print("-" * 92)
    print(f"{'预设':<9}{'点数':>5}{'max|dx|/m':>13}{'max|dy|/m':>13}"
          f"{'权重不符':>9}{'权重和(JS/Py)':>18}  结果")
    for preset in PRESETS:
        py = km.generate_dataset(preset, n, seed)
        jsd = js["datasets"][preset]
        if len(py) != len(jsd):
            print(f"{preset:<9} 点数不一致：Python={len(py)} JS={len(jsd)}")
            failures += 1
            continue
        max_dx = max(abs(p[0] - j["x"]) for p, j in zip(py, jsd))
        max_dy = max(abs(p[1] - j["y"]) for p, j in zip(py, jsd))
        w_mismatch = sum(1 for p, j in zip(py, jsd) if int(p[2]) != int(j["w"]))
        w_js = sum(j["w"] for j in jsd)
        w_py = sum(int(p[2]) for p in py)
        ok = (w_mismatch == 0 and max_dx <= tol and max_dy <= tol and w_js == w_py)
        failures += 0 if ok else 1
        print(f"{preset:<9}{len(py):>5}{max_dx:>13.3e}{max_dy:>13.3e}"
              f"{w_mismatch:>9}{w_js:>9}/{w_py:<8}  {'一致' if ok else '不一致'}")

    # random 预设热点参数比对（x/y/sigma/share）
    print("-" * 92)
    py_hs = km.hotspots_for("random", seed)
    js_hs = js["hotspots"]["random"]
    hs_ok = len(py_hs) == len(js_hs)
    if hs_ok:
        hs_ok = all(
            abs(a["x"] - b["x"]) <= tol and abs(a["y"] - b["y"]) <= tol
            and abs(a["sigma"] - b["sigma"]) <= tol
            and abs(a["share"] - b["share"]) <= 1e-12
            for a, b in zip(py_hs, js_hs)
        )
    failures += 0 if hs_ok else 1
    print(f"random 预设热点参数：{len(py_hs)} 个，"
          f"{'一致' if hs_ok else '不一致'}")

    # K-means 结果对拍（同 seed 同初始化；两侧使用同一条 mulberry32 随机流）
    print("-" * 92)
    print(f"K-means 结果对拍  k={k}  seed={seed}..{seed + n_seeds - 1}  "
          f"预计最大相对 SSE 差<={sse_tol:g}  中心差<={centroid_tol:g} m")
    print(f"{'预设':<9}{'初始化':<10}{'次数':>5}{'迭代不符':>9}{'分配不符':>9}"
          f"{'最差相对SSE差':>16}{'最大中心差/m':>15}  结果")
    km_fail = 0
    for preset in PRESETS:
        py_ds = km.generate_dataset(preset, n, seed)
        for init in ("kmeans++", "random"):
            worst_sse = worst_c = 0.0
            it_bad = assign_bad = 0
            for s_off in range(n_seeds):
                js_seed = (seed + s_off) & 0xFFFFFFFF
                rj = js["kmeans"][preset][init][str(js_seed)]
                rp = km.kmeans(py_ds, k, init, seed=js_seed)
                rel = abs(rp.sse - rj["sse"]) / rj["sse"]
                worst_sse = max(worst_sse, rel)
                cd = max(abs(a[0] - b[0]) + abs(a[1] - b[1])
                         for a, b in zip(rp.centroids, rj["centroids"]))
                worst_c = max(worst_c, cd)
                it_bad += int(rp.iters != rj["iters"])
                assign_bad += int(rp.assign != rj["assign"])
            ok = (it_bad == 0 and assign_bad == 0
                  and worst_sse <= sse_tol and worst_c <= centroid_tol)
            km_fail += 0 if ok else 1
            print(f"{preset:<9}{init:<10}{n_seeds:>5}{it_bad:>9}{assign_bad:>9}"
                  f"{worst_sse:>16.3e}{worst_c:>15.3e}  {'一致' if ok else '不一致'}")
    failures += km_fail

    # 实验协议对拍：网站肘部法（8 个 k）与 runComparison（30×2 次）
    print("-" * 92)
    print("实验协议对拍（workday）：网站肘部法 8 个 k + runComparison 30 次 × 2 初始化")
    py_ds_workday = km.generate_dataset(PRESETS[0], n, seed)
    py_elbow = []
    for kk in range(1, 9):
        best = None
        for run in range(8):
            r = km.kmeans(py_ds_workday, kk, "kmeans++",
                          seed=(seed + kk * 104729 + run * 7919) & 0xFFFFFFFF)
            if best is None or r.sse < best[0]:
                best = (r.sse, r.metrics(py_ds_workday))
        py_elbow.append({"k": kk, "sse": best[0], "meanDist": best[1]["meanDist"]})
    elbow_bad = 0
    worst_elbow = 0.0
    for jr, pr in zip(js["elbow"], py_elbow):
        rel = abs(jr["sse"] - pr["sse"]) / pr["sse"]
        worst_elbow = max(worst_elbow, rel)
        if rel > sse_tol or abs(jr["meanDist"] - pr["meanDist"]) > 1e-6:
            elbow_bad += 1
    print(f"  肘部法 k=1..8：SSE 最大相对差 {worst_elbow:.3e}，不一致 {elbow_bad} 个")
    failures += 0 if elbow_bad == 0 else 1

    py_sses = {"random": [], "kmeans++": []}
    for i in range(30):
        sd = (seed + i * 7919) & 0xFFFFFFFF
        for init in ("random", "kmeans++"):
            py_sses[init].append(km.kmeans(py_ds_workday, 5, init, seed=sd).sse)
    py_best_all = min(py_sses["random"] + py_sses["kmeans++"])
    cmp_bad = 0
    for key, jsn in (("random", js["compare"]["random"]), ("pp", js["compare"]["pp"])):
        vals = py_sses["random" if key == "random" else "kmeans++"]
        mean = sum(vals) / len(vals)
        std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
        py = {"best": min(vals), "mean": mean, "worst": max(vals), "std": std,
              "hit": sum(1 for v in vals if v <= py_best_all * 1.005)}
        worst = max(abs(jsn[k2] - py[k2]) / max(abs(py[k2]), 1e-300)
                    for k2 in ("best", "mean", "worst", "std"))
        ok = worst <= 1e-9 and jsn["hit"] == py["hit"]
        cmp_bad += 0 if ok else 1
        print(f"  {key:9s}：best/mean/worst/std 最大相对差 {worst:.3e}，"
              f"命中 {jsn['hit']}/30 vs {py['hit']}/30  {'一致' if ok else '不一致'}")
    failures += 0 if cmp_bad == 0 else 1
    print("-" * 92)
    print("结论：JS 与 Python 数据集逐点一致（权重完全相等，坐标仅浮点末位差异）；"
          "K-means 同 seed 结果、网站图表数据均一致"
          if failures == 0 else f"结论：发现 {failures} 处不一致")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="JS/Python 数据生成一致性校验")
    parser.add_argument("--seed", type=int, default=km.DEFAULT_SEED)
    parser.add_argument("--n", type=int, default=km.N_POINTS)
    parser.add_argument("--tol", type=float, default=1e-9,
                        help="坐标允许的最大绝对误差（米），默认 1e-9")
    parser.add_argument("--k", type=int, default=5, help="K-means 校验用的簇数，默认 5")
    parser.add_argument("--kmeans-seeds", type=int, default=10,
                        help="K-means 对拍的种子个数，默认 10")
    parser.add_argument("--sse-tol", type=float, default=1e-9,
                        help="K-means SSE 相对误差上限，默认 1e-9")
    parser.add_argument("--centroid-tol", type=float, default=1e-6,
                        help="中心点绝对误差上限（米），默认 1e-6")
    args = parser.parse_args()
    try:
        return compare(args.seed, args.n, args.tol, k=args.k,
                       n_seeds=args.kmeans_seeds, sse_tol=args.sse_tol,
                       centroid_tol=args.centroid_tol)
    except FileNotFoundError as exc:
        print(f"[跳过] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - 对拍脚本需要给出可读的失败原因
        print(f"[失败] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
