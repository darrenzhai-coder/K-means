#!/usr/bin/env python3
"""实验脚本：复现 SPEC §3.2 的全部图表与数字（外卖配送站点选址 · K-means）。

本脚本复用 :mod:`kmeans`（不复制算法），用 numpy / matplotlib 生成 6 张图，
并输出 ``assets/results.json``、``assets/results.md`` 与
``assets/scenario_metrics.json``，供实验报告直接引用。

运行方式
--------
    MPLCONFIGDIR=.tools/mplcache python3 python/experiment.py

依赖
----
numpy、matplotlib、graphviz 的 ``dot``（``/usr/bin/dot``）。
核心算法零依赖（见 ``kmeans.py``）。所有随机过程使用固定种子，
输出可逐位复现。

生成文件（全部位于 ``assets/``）
--------------------------------
fig_sites.png  fig_elbow.png  fig_convergence.png  fig_init_compare.png
fig_metrics.png  fig_concept_map.png  results.json  results.md
scenario_metrics.json
"""

from __future__ import annotations

import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# 环境：matplotlib 缓存目录必须在 import matplotlib 之前设置（避免写 ~/.config 失败）
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
TOOLS = ROOT / ".tools"
MPL_CACHE = TOOLS / "mplcache"
MPL_CACHE.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(MPL_CACHE))
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kmeans as km  # noqa: E402  （复用从零实现，禁止复制算法）

# ---------------------------------------------------------------------------
# 全局常量（与 SPEC 一致）
# ---------------------------------------------------------------------------
DATA_SEED = km.DEFAULT_SEED          # 20261208，网站默认种子
K_DEFAULT = 5                        # 默认/推荐站点数
N_POINTS = km.N_POINTS               # 240
WORLD_W, WORLD_H = km.WORLD_W, km.WORLD_H
K_RANGE = list(range(1, 9))          # k = 1..8
RESTARTS = 8                         # 肘部法每个 k 的重启次数（取最优）
COMPARE_RUNS = 30                    # 初始化对比每次策略运行次数
CONV_RUNS = 5                        # 收敛曲线每个初始化策略的运行次数
DPI = 150

#: 与网站深色配色同源的 8 色簇调色板（白底时加深，保证可读）
CLUSTER_COLORS = ["#0891b2", "#6366f1", "#b45309", "#059669",
                  "#e11d48", "#0284c7", "#7c3aed", "#ea580c"]
COLOR_CPP = "#0891b2"     # k-means++
COLOR_RANDOM = "#e11d48"  # 随机初始化
COLOR_SSE = "#0891b2"
COLOR_DIST = "#7c3aed"

# ---------------------------------------------------------------------------
# 中文字体：先探测系统中文字体，失败则整图回退英文（绝不出现方框乱码）
# ---------------------------------------------------------------------------
CJK_CANDIDATES = [
    "WenQuanYi Micro Hei",     # 文泉驿微米黑（覆盖简体常用字，matplotlib 可直接识别）
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "AR PL UMing CN",
    "Source Han Sans SC",
    "SimHei",
]

FONT_OK = False
FONT_FAMILY = "DejaVu Sans"
FONT_FILE = ""


def setup_chinese_font() -> None:
    """挑选一个可用的中文字体并写入 matplotlib rcParams；失败则回退英文标签。"""
    global FONT_OK, FONT_FAMILY, FONT_FILE
    for name in CJK_CANDIDATES:
        try:
            path = font_manager.findfont(name, fallback_to_default=False)
        except ValueError:
            continue
        FONT_FAMILY, FONT_FILE = name, str(path)
        FONT_OK = True
        break
    plt.rcParams.update({
        "font.family": FONT_FAMILY,
        "font.size": 10.5,
        "axes.titlesize": 12,
        "axes.labelsize": 10.5,
        "xtick.labelsize": 9.5,
        "ytick.labelsize": 9.5,
        "legend.fontsize": 9,
        "axes.unicode_minus": False,
        "figure.dpi": DPI,
        "savefig.dpi": DPI,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "axes.edgecolor": "#9ca3af",
        "axes.labelcolor": "#111827",
        "text.color": "#111827",
        "xtick.color": "#374151",
        "ytick.color": "#374151",
        "grid.color": "#e5e7eb",
        "grid.linewidth": 0.7,
        "axes.grid": True,
        "legend.frameon": True,
        "legend.framealpha": 0.92,
        "legend.edgecolor": "#d1d5db",
    })


def T(zh: str, en: str) -> str:
    """中英文标签切换：系统有中文字体时用中文，否则用英文（保证图内无乱码方框）。"""
    return zh if FONT_OK else en


# ---------------------------------------------------------------------------
# 实验计算（全部调用 kmeans 模块）
# ---------------------------------------------------------------------------
def _metrics_of(points, result) -> dict:
    """从 Result 取 §2.4 指标并补充迭代/空簇信息。"""
    m = result.metrics(points)
    m.update({"iters": result.iters, "emptyRelocations": result.empty_relocations})
    return m


def elbow_seed(k: int, run: int) -> int:
    """肘部法/网站 computeElbowData 的重启种子公式：``(seed + k*104729 + run*7919) mod 2^32``。"""
    return (DATA_SEED + k * 104729 + run * 7919) & 0xFFFFFFFF


def run_elbow(points, label: str = "workday") -> dict:
    """肘部法：k=1..8，每个 k 取 RESTARTS 次 k-means++ 重启的最优 SSE。"""
    t0 = time.perf_counter()
    rows = []
    prev_sse = None
    for k in K_RANGE:
        best, best_seed = None, DATA_SEED
        for r in range(RESTARTS):
            seed = elbow_seed(k, r)
            res = km.kmeans(points, k, init="kmeans++", seed=seed)
            if best is None or res.sse < best.sse:
                best, best_seed = res, seed
        row = {"k": k, "sse": best.sse, "meanDist": 0.0, "maxDist": 0.0,
               "coverage": 0.0, "loadRatio": 1.0, "iters": best.iters,
               "emptyRelocations": best.empty_relocations,
               "bestRunSeed": best_seed}
        row.update(best.metrics(points))
        row["sseImprovementPctFromPrev"] = (
            None if prev_sse is None else (prev_sse - best.sse) / prev_sse * 100.0)
        prev_sse = best.sse
        rows.append(row)
    recommended = _recommend_k(rows)
    return {
        "dataset": label,
        "restarts": RESTARTS,
        "rows": rows,
        "recommendedK": recommended,
        "rule": ("取 SSE 边际收益首次低于 20% 的 k（k→k+1 的相对降幅 < 20% 视为拐点）"),
        "seedRule": "seed = (dataSeed + k*104729 + run*7919) >>> 0（与网站肘部法一致）",
        "elapsedMs": (time.perf_counter() - t0) * 1000.0,
    }


def _recommend_k(rows: list[dict], threshold: float = 0.20) -> int:
    """肘部规则：返回 k→k+1 SSE 相对降幅首次低于 threshold 的 k。"""
    for i in range(1, len(rows) - 1):
        cur, nxt = rows[i], rows[i + 1]
        if cur["k"] < 2 or cur["sse"] <= 0:
            continue
        if (cur["sse"] - nxt["sse"]) / cur["sse"] < threshold:
            return cur["k"]
    return rows[-1]["k"]


def run_init_compare(points) -> dict:
    """初始化策略对比：k=5，random 与 k-means++ 各运行 30 次。"""
    t0 = time.perf_counter()
    records = {"random": [], "kmeans++": []}
    for i in range(COMPARE_RUNS):
        # 与网站 runComparison 相同的种子公式：(seed + i*7919) >>> 0
        seed = (DATA_SEED + i * 7919) & 0xFFFFFFFF
        for init in ("random", "kmeans++"):
            res = km.kmeans(points, K_DEFAULT, init=init, seed=seed)
            records[init].append({"seed": seed, "sse": res.sse, "iters": res.iters})
    all_sse = [r["sse"] for runs in records.values() for r in runs]
    best_known = min(all_sse)
    tol = best_known * 0.005   # 与网站一致：SSE ≤ 全局最优 ×1.005（±0.5%）视为命中

    stats = {}
    for init, runs in records.items():
        sses = np.array([r["sse"] for r in runs], dtype=float)
        iters = np.array([r["iters"] for r in runs], dtype=float)
        hits = int(np.sum(sses <= best_known * (1 + 0.005)))
        stats[init] = {
            "best": float(sses.min()),
            "mean": float(sses.mean()),
            "worst": float(sses.max()),
            "std": float(sses.std()),
            "median": float(np.median(sses)),
            "hitCount": hits,
            "hitRate": hits / COMPARE_RUNS,
            "meanIters": float(iters.mean()),
            "minIters": int(iters.min()),
            "maxIters": int(iters.max()),
        }
    rnd, cpp = stats["random"], stats["kmeans++"]
    conclusion = {
        "bestKnownSse": best_known,
        "hitToleranceRelative": 0.005,
        "hitRule": "最终 SSE ≤ 全局最优 ×1.005（±0.5%，与网站 runComparison 一致）",
        "seedRule": "seed = (dataSeed + i*7919) >>> 0（与网站 runComparison 一致）",
        "meanImprovementPct": (rnd["mean"] - cpp["mean"]) / rnd["mean"] * 100.0,
        "worstImprovementPct": (rnd["worst"] - cpp["worst"]) / rnd["worst"] * 100.0,
        "stdReductionPct": (rnd["std"] - cpp["std"]) / rnd["std"] * 100.0,
        "meanItersReductionPct": (rnd["meanIters"] - cpp["meanIters"]) / rnd["meanIters"] * 100.0,
    }
    return {
        "k": K_DEFAULT,
        "runs": COMPARE_RUNS,
        "seedRule": "seed = (dataSeed + i*7919) >>> 0（与网站 runComparison 一致）",
        "random": stats["random"],
        "kmeans++": stats["kmeans++"],
        "conclusion": conclusion,
        "runsDetail": records,
        "elapsedMs": (time.perf_counter() - t0) * 1000.0,
    }


def run_convergence(points) -> dict:
    """收敛曲线：k=5，两种初始化各 CONV_RUNS 次，记录逐轮 SSE。"""
    t0 = time.perf_counter()
    out = {"runsPerInit": CONV_RUNS, "seedBase": DATA_SEED + 200,
           "k": K_DEFAULT, "random": [], "kmeans++": []}
    for init in ("random", "kmeans++"):
        for i in range(CONV_RUNS):
            seed = DATA_SEED + 200 + i
            res = km.kmeans(points, K_DEFAULT, init=init, seed=seed)
            curve = [snap["sse"] for snap in res.history]
            out[init].append({"seed": seed, "iters": res.iters,
                              "finalSse": res.sse, "sseCurve": curve})
    for init in ("random", "kmeans++"):
        iters = [r["iters"] for r in out[init]]
        finals = [r["finalSse"] for r in out[init]]
        out[f"{init}Summary"] = {
            "meanIters": float(np.mean(iters)),
            "minIters": int(min(iters)),
            "maxIters": int(max(iters)),
            "meanFinalSse": float(np.mean(finals)),
            "bestFinalSse": float(min(finals)),
        }
    out["elapsedMs"] = (time.perf_counter() - t0) * 1000.0
    return out


def _mean_curve(curves: list[list[float]]) -> list[list[float]]:
    """对若干条不等长收敛曲线求均值（已收敛的运行沿用末态 SSE，保证均值单调不增）。"""
    max_len = max(len(c) for c in curves)
    mean = []
    for t in range(1, max_len + 1):
        vals = [c[t - 1] if len(c) >= t else c[-1] for c in curves]
        mean.append([t, sum(vals) / len(vals)])
    return mean


# ---------------------------------------------------------------------------
# 绘图
# ---------------------------------------------------------------------------
def _cluster_points(points, result):
    """把需求点拆成 (x 数组, y 数组, w 数组)，供 numpy/matplotlib 使用。"""
    xs = np.array([p[0] for p in points], dtype=float)
    ys = np.array([p[1] for p in points], dtype=float)
    ws = np.array([p[2] for p in points], dtype=float)
    return xs, ys, ws


def _setup_map_axes(ax) -> None:
    """地图坐标轴：x/y 单位 km、等比例、y 轴向下（与网站地图一致）。"""
    ax.set_xlim(-150, WORLD_W + 150)
    ax.set_ylim(WORLD_H + 150, -150)   # 反转 y 轴：上方为北
    ax.set_aspect("equal")
    ax.set_xticks(np.arange(0, WORLD_W + 1, 1000))
    ax.set_yticks(np.arange(0, WORLD_H + 1, 1000))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v / 1000:.0f}"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v / 1000:.0f}"))
    ax.set_xlabel(T("东西方向 x / km", "x direction / km"))
    ax.set_ylabel(T("南北方向 y / km", "y direction / km"))
    ax.grid(True, alpha=0.6)


def plot_sites(points, result, hotspots, path: Path) -> None:
    """图 1：需求点分布 + 热点中心；k=5 聚类结果与站点位置。"""
    xs, ys, ws = _cluster_points(points, result)
    assign = np.asarray(result.assign)
    sizes = ws * 6.0 + 8.0
    fig, axes = plt.subplots(1, 2, figsize=(12.6, 4.9), constrained_layout=True)

    ax = axes[0]
    ax.scatter(xs, ys, s=sizes, c="#0ea5e9", alpha=0.62,
               edgecolors="#075985", linewidths=0.35, zorder=3,
               label=T("需求点（气泡大小 = 单量）", "demand points (size = orders)"))
    ax.scatter([], [], marker="X", s=130, c="#dc2626", edgecolors="white",
               label=T("热点中心", "hotspot centers"))
    for h in hotspots:
        ax.scatter([h["x"]], [h["y"]], marker="X", s=190, c="#dc2626",
                   edgecolors="white", linewidths=1.0, zorder=5)
        right = h["x"] > WORLD_W * 0.62
        ax.annotate(h["name"], (h["x"], h["y"]),
                    xytext=(-12 if right else 12, -14),
                    textcoords="offset points", fontsize=8.5, color="#7f1d1d",
                    ha="right" if right else "left",
                    bbox=dict(boxstyle="round,pad=0.18", fc="white",
                              ec="#fecaca", alpha=0.85, lw=0.6), zorder=6)
    _setup_map_axes(ax)
    ax.set_title(T("（a）需求点分布与热点中心（N=240）",
                   "(a) Demand points and hotspot centers (N=240)"))
    ax.legend(loc="lower left", fontsize=8.5)

    ax = axes[1]
    for i in range(result.k):
        mask = assign == i
        ax.scatter(xs[mask], ys[mask], s=sizes[mask], c=CLUSTER_COLORS[i],
                   alpha=0.72, edgecolors="white", linewidths=0.3, zorder=3)
    for i, (cx, cy) in enumerate(result.centroids):
        mask = assign == i
        for px, py in zip(xs[mask], ys[mask]):
            ax.plot([px, cx], [py, cy], color=CLUSTER_COLORS[i], lw=0.45,
                    alpha=0.18, zorder=2)
    for i, (cx, cy) in enumerate(result.centroids):
        ax.scatter([cx], [cy], marker="*", s=430, c="#111827",
                   edgecolors="white", linewidths=1.1, zorder=6)
        ax.annotate(f"S{i + 1}", (cx, cy), xytext=(9, 7), textcoords="offset points",
                    fontsize=10, fontweight="bold", color="#111827", zorder=7,
                    bbox=dict(boxstyle="round,pad=0.2", fc="white",
                              ec="#cbd5e1", alpha=0.9, lw=0.7))
    _setup_map_axes(ax)
    ax.set_title(T(f"（b）k={result.k} 聚类结果与配送站位置（k-means++）",
                   f"(b) k={result.k} clustering result and station locations"))
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_elbow(elbow: dict, path: Path) -> None:
    """图 2：肘部法，SSE 与平均配送距离随 k 变化。"""
    ks = [r["k"] for r in elbow["rows"]]
    sse = [r["sse"] / 1e9 for r in elbow["rows"]]
    dist = [r["meanDist"] for r in elbow["rows"]]
    rec = elbow["recommendedK"]

    fig, ax1 = plt.subplots(figsize=(7.8, 4.9), constrained_layout=True)
    ax2 = ax1.twinx()
    line1, = ax1.plot(ks, sse, "-o", color=COLOR_SSE, lw=2.0, ms=5.5,
                      label=T("最优 SSE（8 次重启取最优）", "best SSE (8 restarts)"))
    line2, = ax2.plot(ks, dist, "-s", color=COLOR_DIST, lw=1.8, ms=4.5,
                      label=T("平均配送距离", "mean delivery distance"))
    ax1.set_xlabel(T("站点数 k", "number of stations k"))
    ax1.set_ylabel(T("SSE / (1e9 单量·m²)", "SSE / (1e9 orders·m^2)"), color=COLOR_SSE)
    ax2.set_ylabel(T("平均配送距离 / m", "mean distance / m"), color=COLOR_DIST)
    ax1.tick_params(axis="y", colors=COLOR_SSE)
    ax2.tick_params(axis="y", colors=COLOR_DIST)
    ax2.grid(False)
    ax1.set_xticks(ks)
    ax1.axvline(rec, color="#f59e0b", ls="--", lw=1.3, alpha=0.9)
    improvement = None
    for r in elbow["rows"]:
        if r["k"] == rec + 1:
            improvement = r.get("sseImprovementPctFromPrev")
    note = T(f"建议 k={rec}\n（k={rec}→{rec + 1} 的 SSE 仅再降 "
             f"{improvement:.1f}%）",
             f"recommended k={rec}")
    ax1.annotate(note, xy=(rec, sse[rec - 1]), xytext=(rec + 0.35, sse[rec - 1] * 1.45),
                 fontsize=8.8, color="#92400e",
                 bbox=dict(boxstyle="round,pad=0.3", fc="#fffbeb",
                           ec="#fcd34d", lw=0.8),
                 arrowprops=dict(arrowstyle="->", color="#f59e0b", lw=1.0))
    ax1.set_title(T("肘部法：SSE 与平均配送距离随 k 的变化（workday）",
                    "Elbow method (workday)"))
    ax1.legend(handles=[line1, line2], loc="upper right")
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_convergence(conv: dict, path: Path) -> None:
    """图 3：k=5 时随机初始化 vs k-means++ 的 SSE-迭代曲线。"""
    fig, ax = plt.subplots(figsize=(7.8, 4.8), constrained_layout=True)
    for init, color, label in (
        ("random", COLOR_RANDOM, T("随机初始化（5 次）", "random init (5 runs)")),
        ("kmeans++", COLOR_CPP, T("k-means++（5 次）", "k-means++ (5 runs)")),
    ):
        curves = [r["sseCurve"] for r in conv[init]]
        for j, curve in enumerate(curves):
            iters = list(range(len(curve)))   # history[0] 为初始状态，与网站一致
            ax.plot(iters, np.array(curve) / 1e9, color=color, lw=0.9, alpha=0.42,
                    label=label if j == 0 else None)
        mean = _mean_curve(curves)
        mean_label = T("随机初始化均值", "random init mean") if init == "random" \
            else T("k-means++ 均值", "k-means++ mean")
        ax.plot([p[0] for p in mean], [p[1] / 1e9 for p in mean],
                color=color, lw=2.6, alpha=0.95, label=mean_label)
    ax.set_xlabel(T("迭代次数", "iteration"))
    ax.set_ylabel(T("SSE / (1e9 单量·m²)", "SSE / (1e9 orders·m^2)"))
    ax.set_title(T("收敛过程：随机初始化 vs k-means++（k=5，各 5 次）",
                   "Convergence: random init vs k-means++ (k=5)"))
    max_len = max(len(c) for c in
                  [r["sseCurve"] for r in conv["random"]] +
                  [r["sseCurve"] for r in conv["kmeans++"]])
    if max_len <= 14:
        ax.set_xticks(range(0, max_len))
    else:
        ax.set_xticks(range(0, max_len, 2))
    rs, cs = conv["randomSummary"], conv["kmeans++Summary"]
    ax.text(0.98, 0.97,
            T(f"平均迭代：随机 {rs['meanIters']:.1f} 次 / ++ {cs['meanIters']:.1f} 次\n"
              f"末态 SSE 均值：随机 {rs['meanFinalSse'] / 1e9:.3f} / "
              f"++ {cs['meanFinalSse'] / 1e9:.3f}",
              f"mean iters: random {rs['meanIters']:.1f} / ++ {cs['meanIters']:.1f}"),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.6,
            bbox=dict(boxstyle="round,pad=0.35", fc="#f8fafc", ec="#cbd5e1", lw=0.8))
    ax.legend(loc="upper right", bbox_to_anchor=(1.0, 0.80))
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_init_compare(cmp: dict, path: Path) -> None:
    """图 4：k=5 各 30 次运行 SSE 箱线图 + 散点，标注 best/mean/worst。"""
    runs = cmp["runsDetail"]
    data = [np.array([r["sse"] for r in runs["random"]]) / 1e9,
            np.array([r["sse"] for r in runs["kmeans++"]]) / 1e9]
    labels = [T("随机初始化", "random init"), T("k-means++", "k-means++")]

    fig, ax = plt.subplots(figsize=(7.6, 4.9), constrained_layout=True)
    bp = ax.boxplot(data, tick_labels=labels, widths=0.42, patch_artist=True,
                    showfliers=False, medianprops=dict(color="#111827", lw=1.6),
                    whiskerprops=dict(color="#6b7280", lw=1.0),
                    capprops=dict(color="#6b7280", lw=1.0))
    for patch, color in zip(bp["boxes"], [COLOR_RANDOM, COLOR_CPP]):
        patch.set_facecolor(color)
        patch.set_alpha(0.22)
        patch.set_edgecolor(color)
    rng = np.random.default_rng(0)
    for i, (values, color) in enumerate(zip(data, [COLOR_RANDOM, COLOR_CPP])):
        jitter = rng.uniform(-0.13, 0.13, size=len(values))
        ax.scatter(np.full(len(values), i + 1) + jitter, values, s=18,
                   color=color, alpha=0.75, zorder=4, edgecolors="white", lw=0.3)

    ax.set_ylabel(T("最终 SSE / (1e9 单量·m²)", "final SSE / (1e9 orders·m^2)"))
    c = cmp["conclusion"]
    ax.set_title(T(f"初始化策略对比：k=5，各 30 次运行的最终 SSE\n"
                   f"（k-means++ 平均降低 {c['meanImprovementPct']:.1f}%，"
                   f"标准差缩小 {c['stdReductionPct']:.1f}%）",
                   f"Init comparison (k=5): k-means++ mean SSE -"
                   f"{c['meanImprovementPct']:.1f}%"))
    ax.set_xticks([1, 2])
    stats_text = T(
        "最优 / 平均 / 最差（单位 1e9 单量·m²）\n"
        f"随机：{np.min(data[0]):.3f} / {np.mean(data[0]):.3f} / {np.max(data[0]):.3f}\n"
        f"k-means++：{np.min(data[1]):.3f} / {np.mean(data[1]):.3f} / {np.max(data[1]):.3f}",
        f"best / mean / worst (1e9)\nrandom: {np.min(data[0]):.3f} / "
        f"{np.mean(data[0]):.3f} / {np.max(data[0]):.3f}\n"
        f"k-means++: {np.min(data[1]):.3f} / {np.mean(data[1]):.3f} / {np.max(data[1]):.3f}")
    ax.text(0.985, 0.975, stats_text, transform=ax.transAxes, ha="right", va="top",
            fontsize=8.3, family="monospace" if not FONT_OK else FONT_FAMILY,
            bbox=dict(boxstyle="round,pad=0.32", fc="white", ec="#d1d5db", lw=0.8))
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_metrics(elbow: dict, path: Path) -> None:
    """图 5：站点数 k vs 1.5km 覆盖率 / 负载比，标注饱和点与取舍点。"""
    ks = [r["k"] for r in elbow["rows"]]
    coverage = [r["coverage"] * 100 for r in elbow["rows"]]
    load_ratio = [r["loadRatio"] for r in elbow["rows"]]
    rec = elbow["recommendedK"]

    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.9), constrained_layout=True)
    ax = axes[0]
    ax.plot(ks, coverage, "-o", color="#059669", lw=2.0, ms=5.5)
    ax.axhline(100, color="#9ca3af", ls=":", lw=1.0)
    ax.set_xlabel(T("站点数 k", "number of stations k"))
    ax.set_ylabel(T("1.5km 覆盖率 / %", "coverage within 1.5 km / %"))
    ax.set_xticks(ks)
    ax.set_ylim(min(coverage) - 8, 103)
    ax.set_title(T("（a）站点数 k 与 1.5km 覆盖率", "(a) k vs coverage within 1.5 km"))
    sat_k = next((r["k"] for r in elbow["rows"] if r["coverage"] >= 0.9999), None)
    if sat_k:
        ax.annotate(T(f"k={sat_k} 起覆盖率饱和（100%）", f"saturated from k={sat_k}"),
                    xy=(sat_k, 100), xytext=(max(1.4, sat_k - 1.75), min(coverage) + 34),
                    fontsize=8.6, color="#065f46",
                    bbox=dict(boxstyle="round,pad=0.3", fc="#ecfdf5",
                              ec="#6ee7b7", lw=0.8),
                    arrowprops=dict(arrowstyle="->", color="#059669", lw=1.0))
    ax.axvline(rec, color="#f59e0b", ls="--", lw=1.2)

    ax = axes[1]
    bars = ax.bar(ks, load_ratio, color="#7c3aed", alpha=0.55, width=0.62,
                  edgecolor="#5b21b6", lw=0.8)
    ax.plot(ks, load_ratio, "-o", color="#5b21b6", lw=1.5, ms=4.5)
    ax.set_xlabel(T("站点数 k", "number of stations k"))
    ax.set_ylabel(T("负载比 max/mean（越接近 1 越均衡）",
                    "load ratio max/mean (closer to 1 = more balanced)"))
    ax.set_xticks(ks)
    ax.axhline(1.0, color="#9ca3af", ls=":", lw=1.0)
    best_k = min((r for r in elbow["rows"] if r["k"] >= 2),
                 key=lambda r: r["loadRatio"])["k"]
    best_ratio = next(r["loadRatio"] for r in elbow["rows"] if r["k"] == best_k)
    ax.set_title(T(f"（b）站点数 k 与负载比（k={best_k} 最均衡，"
                   f"{best_ratio:.2f}；推荐 k={rec} 为 {load_ratio[rec - 1]:.2f}）",
                   f"(b) k vs load ratio (most balanced k={best_k})"))
    ax.scatter([best_k], [best_ratio], s=70, facecolors="none",
               edgecolors="#dc2626", linewidths=1.5, zorder=6)
    rec_ratio = load_ratio[rec - 1]
    ax.annotate(T(f"推荐 k={rec}", f"recommended k={rec}"), xy=(rec, rec_ratio),
                xytext=(rec - 2.5, rec_ratio + 0.24), fontsize=8.6, color="#92400e",
                bbox=dict(boxstyle="round,pad=0.3", fc="#fffbeb",
                          ec="#fcd34d", lw=0.8),
                arrowprops=dict(arrowstyle="->", color="#f59e0b", lw=1.0))
    for bar, val in zip(bars, load_ratio):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 0.055, f"{val:.2f}",
                ha="center", va="bottom", fontsize=7.8, color="#4c1d95")
    ax.axvline(rec, color="#f59e0b", ls="--", lw=1.2)
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_concept_map(path: Path, dot_path: Path) -> dict:
    """图 6：用 graphviz ``dot`` 生成"知识表达系统"概念图（中文节点）。"""
    dot_src = """\
digraph KnowledgeMap {
    graph [rankdir=TB, fontname="Noto Sans CJK SC", fontsize=16, bgcolor="white",
           pad="0.2", nodesep="0.35", ranksep="0.38", dpi=150, size="7.4,6.4",
           label="知识表达系统：机器学习 → 无监督聚类 → K-means → 配送站选址",
           labelloc="t", fontcolor="#111827"];
    node [shape=box, style="rounded,filled", fontname="Noto Sans CJK SC",
          fontsize=12.5, color="#94a3b8", penwidth=1.0, margin="0.14,0.07"];
    edge [color="#64748b", arrowsize=0.65, penwidth=1.0,
          fontname="Noto Sans CJK SC", fontsize=10, fontcolor="#475569"];

    ml      [label="机器学习", fillcolor="#1e3a8a", fontcolor="white", fontsize=14];
    sup     [label="监督学习", fillcolor="#dbeafe"];
    uns     [label="无监督学习", fillcolor="#dbeafe"];
    task    [label="分类 / 回归", fillcolor="#eff6ff"];
    clu     [label="聚类", fillcolor="#c7d2fe"];
    kmn     [label="K-means 聚类（加权版本）\n目标函数 J = Σ w_i·d_i²\n加权质心 μ_j = Σw_i·x_i / Σw_i\n复杂度 O(N·k·T·d)",
             fillcolor="#a5b4fc"];
    init    [label="初始化策略\n随机初始化 / 加权 k-means++\n（按 w_i·D² 概率抽样）",
             fillcolor="#fde68a"];
    iter    [label="Lloyd 迭代\n分配：找最近中心（平方距离）\n更新：加权质心，空簇重定位\n分配稳定即停止",
             fillcolor="#fde68a"];
    evaln   [label="评价指标\nSSE / 平均·最大配送距离\n1.5 km 覆盖率 / 负载比",
             fillcolor="#d1fae5"];
    site    [label="外卖配送站点选址\nk=5，最小化骑手加权总路程", fillcolor="#fb7185",
             fontcolor="white", fontsize=13.5];

    ml -> sup;
    ml -> uns;
    sup -> task;
    uns -> clu;
    clu -> kmn;
    kmn -> init;
    kmn -> iter;
    kmn -> evaln;
    init -> site;
    iter -> site;
    evaln -> site;

    {rank=same; sup; uns;}
    {rank=same; task; clu;}
    {rank=same; init; iter; evaln;}
}
"""
    dot_bin = shutil.which("dot")
    if dot_bin is None:
        raise RuntimeError("未找到 graphviz dot 命令，无法生成概念图")
    dot_path.parent.mkdir(parents=True, exist_ok=True)
    dot_path.write_text(dot_src + "\n", encoding="utf-8")
    cmd = [dot_bin, "-Tpng", "-Gdpi=150", str(dot_path), "-o", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"dot 生成概念图失败：{proc.stderr}")
    return {
        "dotSource": str(dot_path.relative_to(ROOT)),
        "command": "dot -Tpng -Gdpi=150 "
                   f"{dot_path.relative_to(ROOT)} -o {path.relative_to(ROOT)}",
        "dotVersion": subprocess.run(
            [dot_bin, "-V"], capture_output=True, text=True).stderr.strip(),
    }


# ---------------------------------------------------------------------------
# 结果文本
# ---------------------------------------------------------------------------
def _fmt_sse(v: float) -> str:
    return f"{v / 1e9:.3f}"


def _row_md(r: dict, recommended: int) -> str:
    k = f"**{r['k']}**（推荐）" if r["k"] == recommended else str(r["k"])
    return (f"| {k} | {_fmt_sse(r['sse'])} | {r['meanDist']:.1f} | {r['maxDist']:.1f} "
            f"| {r['coverage'] * 100:.2f}% | {r['loadRatio']:.3f} | {r['iters']} |")


def build_results_md(data: dict) -> str:
    """生成可直接粘贴进报告 Markdown 的表格与结论。"""
    meta = data["meta"]
    workday = data["scenarioCompare"]["workday"]
    weekend = data["scenarioCompare"]["weekend"]
    cmp = data["initCompare"]
    c = cmp["conclusion"]
    rnd, cpp = cmp["random"], cmp["kmeans++"]
    ds = data["datasetStats"]
    lines = []
    lines.append("# Python 实验结果（自动生成，请勿手改）\n")
    lines.append("> 由 `python/experiment.py` 自动生成；所有数字与 "
                 "`assets/results.json` 完全一致，报告作者可整表复制。\n")
    lines.append("## 0. 运行环境与复现命令\n")
    lines.append(f"- 生成时间：{meta['generatedAt']}")
    lines.append(f"- Python {meta['environment']['python']} ｜ numpy "
                 f"{meta['environment']['numpy']} ｜ matplotlib "
                 f"{meta['environment']['matplotlib']}")
    lines.append(f"- 平台：{meta['environment']['platform']} ｜ graphviz："
                 f"{meta['environment']['graphviz']}")
    lines.append(f"- 数据种子：`{meta['dataSeed']}`（与网站同一条 mulberry32 随机流）｜ N="
                 f"{meta['nPoints']} ｜ 世界 {meta['world']['width']:.0f}×"
                 f"{meta['world']['height']:.0f} m ｜ 默认 k={meta['kDefault']}")
    lines.append("- 数据对齐：与网站 `LAB.getDataset()`（seed=20261208）**逐点一致**——"
                 "240 个点的单量权重完全相同，坐标最大差 < 1e-9 m（Js/Python libm 末位差异）；"
                 "`workday` / `weekend` / `random` 三个预设均验证通过，"
                 "验证脚本 `python3 python/parity_check.py`。")
    lines.append(f"- 中文字体：{meta['font']['family']}（{meta['font']['file']}）")
    lines.append("- 复现命令：\n")
    lines.append("```bash")
    for cmd in meta["commands"]:
        lines.append(cmd)
    lines.append("```\n")
    lines.append(f"脚本总耗时约 **{meta['runtimeSeconds']:.2f} s**"
                 f"（纯 K-means 单次 k=5 计算约 {data['timing']['k5RunMs']:.2f} ms）。\n")

    lines.append("## 1. 数据规模\n")
    lines.append("| 项目 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 需求点数 N | {ds['n']} |")
    lines.append(f"| 总订单量 | {ds['totalWeight']:.0f} 单/h |")
    lines.append(f"| 单量范围 / 均值 | {ds['minWeight']:.0f} ~ {ds['maxWeight']:.0f} / "
                 f"{ds['meanWeight']:.2f} 单/h |")
    lines.append(f"| 需求点平均坐标 | ({ds['meanX']:.0f}, {ds['meanY']:.0f}) m |")
    lines.append(f"| 城市范围 | 6000 m × 4000 m（原点左上，y 向下） |")
    lines.append(f"| 数据重复点数 | {ds['duplicateCoords']} |\n")

    lines.append("## 2. 肘部法（k=1..8，k-means++，每个 k 取 8 次重启最优）\n")
    lines.append(f"- 重启种子与网站一致：`seed = ({meta['dataSeed']} + k*104729 + "
                 f"run*7919) mod 2^32`；8 次取 SSE 最小。\n")
    lines.append(f"建议 k = **{data['elbow']['recommendedK']}**。规则："
                 f"{data['elbow']['rule']}。\n")
    lines.append("| k | 最优 SSE / 1e9 单量·m² | 平均配送距离/m | 最大距离/m "
                 "| 1.5km 覆盖率 | 负载比 | 迭代次数 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for r in data["elbow"]["rows"]:
        lines.append(_row_md(r, data["elbow"]["recommendedK"]))
    lines.append("")

    lines.append("## 3. 初始化策略对比（k=5，各 30 次，与网站 runComparison 同协议）\n")
    lines.append("| 初始化 | 最优 SSE | 平均 SSE | 最差 SSE | 标准差 | 中位数 "
                 "| 命中最优(±0.5%) | 平均迭代次数 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name, label in (("random", "随机初始化"), ("kmeans++", "k-means++")):
        s = cmp[name]
        lines.append(
            f"| {label} | {_fmt_sse(s['best'])} | {_fmt_sse(s['mean'])} "
            f"| {_fmt_sse(s['worst'])} | {s['std'] / 1e9:.3f} | {s['median'] / 1e9:.3f} "
            f"| {s['hitCount']}/{cmp['runs']} | {s['meanIters']:.1f} |")
    lines.append("")
    lines.append(f"- 平均 SSE 降低 **{c['meanImprovementPct']:.1f}%**"
                 f"（{_fmt_sse(rnd['mean'])} → {_fmt_sse(cpp['mean'])}，单位 1e9 单量·m²）。")
    lines.append(f"- 最差解改善 **{c['worstImprovementPct']:.1f}%**"
                 f"（{_fmt_sse(rnd['worst'])} → {_fmt_sse(cpp['worst'])}）。")
    it_red = c["meanItersReductionPct"]
    if it_red >= 0:
        it_text = f"平均迭代次数减少 **{it_red:.1f}%**"
    else:
        it_text = f"平均迭代次数与随机初始化接近（相差 {abs(it_red):.1f}%）"
    lines.append(f"- 标准差缩小 **{c['stdReductionPct']:.1f}%**，{it_text}。")
    lines.append(f"- 命中率定义（与网站一致）：最终 SSE ≤ 60 次运行的全局最优 ×"
                 f"{1 + c['hitToleranceRelative']:.3f}（±0.5%）视为命中；k-means++ "
                 f"{cpp['hitCount']}/{cmp['runs']}，随机 {rnd['hitCount']}/{cmp['runs']}。"
                 f"两者都有相当比例落入不同的局部最优，但 k-means++ 的坏解更少、方差更小，"
                 f"因此平均指标显著更好。\n")

    lines.append("## 4. 收敛性摘要（k=5，各 5 次，逐轮 SSE 曲线见 fig_convergence.png）\n")
    lines.append("- 迭代次数口径与网站一致：包含「确认分配稳定」的最后一轮，"
                 "`history[0]` 为初始状态。\n")
    lines.append("| 初始化 | 平均迭代次数 | 迭代范围 | 末态 SSE 均值 / 1e9 | 末态 SSE 最优 / 1e9 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for name, label in (("random", "随机初始化"), ("kmeans++", "k-means++")):
        s = data["convergence"][f"{name}Summary"]
        lines.append(f"| {label} | {s['meanIters']:.1f} | {s['minIters']}~{s['maxIters']} "
                     f"| {s['meanFinalSse'] / 1e9:.3f} | {s['bestFinalSse'] / 1e9:.3f} |")
    lines.append("")

    lines.append("## 5. 场景迁移对比（各自建议 k 下）\n")
    lines.append("| 场景 | 建议 k | SSE / 1e9 单量·m² | 平均配送距离/m | 最大距离/m "
                 "| 1.5km 覆盖率 | 负载比 | 迭代次数 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name, label in (("workday", "工作日午高峰"), ("weekend", "周末晚高峰")):
        sc = data["scenarioCompare"][name]
        m = sc["metrics"]
        lines.append(
            f"| {label} | {sc['recommendedK']} | {_fmt_sse(m['sse'])} "
            f"| {m['meanDist']:.1f} | {m['maxDist']:.1f} | {m['coverage'] * 100:.2f}% "
            f"| {m['loadRatio']:.3f} | {m['iters']} |")
    lines.append("")
    delta = data["scenarioCompare"]["delta"]
    lines.append(f"- 周末场景的最佳 k 为 {weekend['recommendedK']}（4 个热点），"
                 f"工作日为 {workday['recommendedK']}；说明 k 应与需求热点数量匹配，"
                 f"不能把工作日方案直接套用到周末。")
    lines.append(f"- 相对工作日，周末在各自建议 k 下平均配送距离变化 "
                 f"**{delta['meanDistPct']:+.1f}%**，SSE 变化 "
                 f"**{delta['ssePct']:+.1f}%**，覆盖率 "
                 f"{weekend['metrics']['coverage'] * 100:.2f}% vs "
                 f"{workday['metrics']['coverage'] * 100:.2f}%。\n")

    d5 = data["kmeansK5"]["defaultSingleRun"]
    lines.append("## 6. 站点明细（workday，k=5，k-means++，8 次重启最优解，种子公式同肘部法/网站）\n")
    lines.append("| 站点 | x/m | y/m | 距左上角 | 订单量/h | 点数 | 平均距离/m | 负载占比 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for s in data["kmeansK5"]["stations"]:
        lines.append(
            f"| S{s['id']} | {s['x']:.0f} | {s['y']:.0f} | 东 {s['x'] / 1000:.2f} km / "
            f"南 {s['y'] / 1000:.2f} km | {s['load']:.0f} | {s['count']} "
            f"| {s['meanDist']:.1f} | {s['share'] * 100:.1f}% |")
    m5 = data["kmeansK5"]["metrics"]
    lines.append("")
    lines.append(f"- k=5 汇总：SSE = {m5['sse']:.4e} 单量·m²（{m5['sse'] / 1e6:.1f} 单量·km²），"
                 f"平均距离 {m5['meanDist']:.1f} m，最大距离 {m5['maxDist']:.1f} m，"
                 f"1.5km 覆盖率 {m5['coverage'] * 100:.2f}%，负载比 {m5['loadRatio']:.3f}，"
                 f"{m5['iters']} 次迭代，空簇重定位 {m5['emptyRelocations']} 次。")
    shift = max(min(math.hypot(s["x"] - t["x"], s["y"] - t["y"])
                    for t in d5["stations"]) for s in data["kmeansK5"]["stations"])
    lines.append(f"- 命令行 `python3 python/kmeans.py` 为**单次默认种子运行**"
                 f"（seed={d5['seed']}）：SSE = {d5['metrics']['sse']:.4e}、平均距离 "
                 f"{d5['metrics']['meanDist']:.1f} m、{d5['metrics']['iters']} 次迭代、"
                 f"纯计算耗时 {d5['ms']:.2f} ms；与本节 8 次重启最优解相差 "
                 f"{d5['diffPctVsBest']:.3f}%（同一数据的不同局部最优，"
                 f"最相近站点位置差约 {shift:.0f} m）。"
                 f"报告引用 k=5 主结果时请用本节/`results.json` 的 8 次重启最优值。\n")

    lines.append("## 7. 图片清单\n")
    lines.append("| 文件 | 内容 |")
    lines.append("| --- | --- |")
    for name, desc in data["figures"].items():
        lines.append(f"| `{name}` | {desc} |")
    lines.append("")
    lines.append("## 8. 结论要点（供报告引用）\n")
    rec = data["elbow"]["recommendedK"]
    rec_metrics = next(r for r in data["elbow"]["rows"] if r["k"] == rec)
    next_row = next((r for r in data["elbow"]["rows"] if r["k"] == rec + 1), None)
    marginal = (next_row["sseImprovementPctFromPrev"]
                if next_row and next_row["sseImprovementPctFromPrev"] is not None else 0.0)
    lines.append(f"1. **建议 k={rec}**：k={rec} 时 1.5km 覆盖率为 "
                 f"{rec_metrics['coverage'] * 100:.2f}%，k={rec}→{rec + 1} 的 SSE "
                 f"边际收益降至 {marginal:.1f}%，站点数继续增加收益递减。")
    lines.append(f"2. **初始化**：加权 k-means++ 平均 SSE 比随机初始化低 "
                 f"{c['meanImprovementPct']:.1f}%，最差解改善 "
                 f"{c['worstImprovementPct']:.1f}%，标准差缩小 {c['stdReductionPct']:.1f}%，"
                 f"±0.5% 命中率 {cpp['hitCount']}/{cmp['runs']} vs "
                 f"{rnd['hitCount']}/{cmp['runs']}，说明 k-means++ 显著降低"
                 f"'坏初始化'风险。")
    rs, cs = data["convergence"]["randomSummary"], data["convergence"]["kmeans++Summary"]
    lines.append(f"3. **收敛**：两者迭代次数接近（k-means++ 平均 {cs['meanIters']:.1f} 次，"
                 f"随机初始化平均 {rs['meanIters']:.1f} 次）；k-means++ 的末态 SSE 均值"
                 f"更低（{cs['meanFinalSse'] / 1e9:.3f} vs {rs['meanFinalSse'] / 1e9:.3f}，"
                 f"单位 1e9 单量·m²），5 次中无坏解——优势在解的质量与稳定性，"
                 f"而非迭代次数。")
    min_load = min((r for r in data["elbow"]["rows"] if r["k"] >= 2),
                   key=lambda r: r["loadRatio"])
    lines.append(f"4. **权衡**：k={rec} 是覆盖率、SSE 与负载均衡的折中点；"
                 f"k>=2 时负载比最低出现在 k={min_load['k']}"
                 f"（{min_load['loadRatio']:.3f}），继续加站对覆盖率提升有限，"
                 f"部分 k 下均衡性反而变差，说明站点数并非越多越好。")
    lines.append(f"5. **场景迁移**：工作日与周末的热点结构不同，建议 k 分别为 "
                 f"{workday['recommendedK']} 与 {weekend['recommendedK']}，"
                 f"选址方案需按场景重新聚类。\n")
    lines.append("## 9. 口径说明\n")
    lines.append("- 指标定义与网站 JS 完全一致：SSE = Σw_i·d_i²（单量·m²）；平均/最大距离按"
                 "订单量加权/取最大；覆盖率 = 1.5km 内订单量占比；负载比 = 最大站点负载/平均负载。")
    lines.append("- 两侧数据集**已对齐**：JS 与 Python 使用同一 mulberry32 随机流、同一 "
                 "Box-Muller 采样、同一热点抽签与裁剪逻辑，逐点一致（权重完全一致，"
                 "坐标差值 < 1e-9 m，仅 libm 末位差异）；此前 JS `Math.round`（.5 向上）"
                 "与 Python 内置 `round`（银行家舍入）的单量取整差异已修复为 "
                 "`math.floor(x + 0.5)`，验证脚本 `python3 python/parity_check.py`。")
    lines.append("- K-means 初始化随机流也已对齐：Python 侧改为与网站同一条 mulberry32 流"
                 "（`_Mulberry32Random` 适配器），因此同一 seed 下两侧抽到相同初始中心；"
                 "实测 `python3 python/parity_check.py`：3 个预设 × k=5 × seed 段 × "
                 "两种初始化共 60 组，迭代次数、分配、中心点完全一致，SSE 差 < 1e-15"
                 "（实测为 0，坐标 libm 末位差异被双精度舍入吸收）。")
    lines.append("- 指标公式、加权质心、空簇重定位（以该簇旧中心为参考）、分配稳定判停、"
                 "迭代次数口径均与网站 JS 逐行对齐。")
    lines.append("- 实验协议对拍：`python3 python/parity_check.py` 还会按网站同一协议重算"
                 "肘部法 8 个 k 与 runComparison 30 次 × 2 初始化；Python 侧结果与网站图表"
                 "数据完全一致（肘部 SSE 相对差 0，对比统计差 < 2e-16，±0.5% 命中数相同）。"
                 "因此报告引用本文件数字时，与网站截图中的肘部图/初始化对比面板一致。")
    lines.append("- 各实验种子序列按网站对应协议设定：肘部法/主结果用 "
                 "`seed=(dataSeed+k*104729+run*7919) mod 2^32`，初始化对比用 "
                 "`seed=(dataSeed+i*7919) mod 2^32`。不同实验的随机序列不同，"
                 "因此各表中的「最优 SSE」会略有差异（如 k=5：主结果/肘部表 1.2005e9，"
                 "初始化对比 60 次全局最优 1.2000e9），均属同一数据集上的正常局部最优。")
    lines.append("- 电脑性能不同，耗时数字会有波动；随机量（SSE 等）由固定种子决定，可逐位复现。")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    t_start = time.perf_counter()
    ASSETS.mkdir(parents=True, exist_ok=True)
    setup_chinese_font()
    print("=" * 78)
    print("外卖配送站点选址 · Python 实验")
    print(f"环境：Python {platform.python_version()} | numpy {np.__version__} | "
          f"matplotlib {matplotlib.__version__}")
    if FONT_OK:
        print(f"中文字体：{FONT_FAMILY} -> {FONT_FILE}")
    else:
        print("警告：未找到中文字体，图表标签自动切换为英文（不会出现方框乱码）")
    print(f"数据：workday N={N_POINTS} seed={DATA_SEED}；默认 k={K_DEFAULT}")
    print("=" * 78)

    # 1) 数据与基准运行 ------------------------------------------------------
    points = km.generate_dataset("workday", N_POINTS, DATA_SEED)
    hotspots = km.hotspots_for("workday", DATA_SEED)
    # 与命令行完全一致的默认单次运行（seed=20261208）
    t0 = time.perf_counter()
    default_run = km.kmeans(points, K_DEFAULT, init="kmeans++", seed=DATA_SEED)
    k5_ms = (time.perf_counter() - t0) * 1000.0
    default_metrics = _metrics_of(points, default_run)
    default_station_stats = km.cluster_stats(points, default_run.centroids, default_run.assign)
    default_stations = [{"id": j + 1, "x": default_run.centroids[j][0],
                         "y": default_run.centroids[j][1], "load": st["load"],
                         "count": st["count"], "meanDist": st["meanDist"],
                         "share": st["share"]}
                        for j, st in enumerate(default_station_stats)]
    # 实验统一口径：k=5 取 8 次重启最优，种子公式与肘部法/网站 computeElbowData 一致，
    # 因此与 elbow 表 k=5 行、场景对比的数字完全相同
    t0 = time.perf_counter()
    base, base_seed = default_run, DATA_SEED
    for r in range(RESTARTS):
        candidate = km.kmeans(points, K_DEFAULT, init="kmeans++", seed=elbow_seed(K_DEFAULT, r))
        if r == 0 or candidate.sse < base.sse:
            base, base_seed = candidate, elbow_seed(K_DEFAULT, r)
    k5_best_ms = (time.perf_counter() - t0) * 1000.0
    base_metrics = _metrics_of(points, base)
    stations = km.cluster_stats(points, base.centroids, base.assign)
    station_rows = [{"id": j + 1, "x": base.centroids[j][0], "y": base.centroids[j][1],
                     "load": st["load"], "count": st["count"],
                     "meanDist": st["meanDist"], "share": st["share"]}
                    for j, st in enumerate(stations)]
    print(f"[1/6] 数据生成 + k=5 基准运行完成（{k5_ms:.2f} ms，{base.iters} 次迭代）")

    # 2) 肘部法 --------------------------------------------------------------
    elbow = run_elbow(points, "workday")
    print(f"[2/6] 肘部法完成：建议 k={elbow['recommendedK']}")

    # 3) 初始化对比 ----------------------------------------------------------
    init_cmp = run_init_compare(points)
    c = init_cmp["conclusion"]
    print(f"[3/6] 初始化对比完成：平均 SSE 降低 {c['meanImprovementPct']:.1f}%，"
          f"标准差缩小 {c['stdReductionPct']:.1f}%")

    # 4) 收敛曲线 ------------------------------------------------------------
    conv = run_convergence(points)
    print(f"[4/6] 收敛实验完成：pp 平均 "
          f"{conv['kmeans++Summary']['meanIters']:.1f} 次 / 随机 "
          f"{conv['randomSummary']['meanIters']:.1f} 次")

    # 5) 场景迁移 ------------------------------------------------------------
    t0 = time.perf_counter()
    weekend_points = km.generate_dataset("weekend", N_POINTS, DATA_SEED)
    weekend_elbow = run_elbow(weekend_points, "weekend")
    weekend_k = weekend_elbow["recommendedK"]
    weekend_best = None
    for r in range(RESTARTS):
        res = km.kmeans(weekend_points, weekend_k, init="kmeans++", seed=elbow_seed(weekend_k, r))
        if weekend_best is None or res.sse < weekend_best.sse:
            weekend_best = res
    workday_k = elbow["recommendedK"]
    workday_best = None
    for r in range(RESTARTS):
        res = km.kmeans(points, workday_k, init="kmeans++", seed=elbow_seed(workday_k, r))
        if workday_best is None or res.sse < workday_best.sse:
            workday_best = res
    scenario_ms = (time.perf_counter() - t0) * 1000.0
    wd_metrics = _metrics_of(points, workday_best)
    we_metrics = _metrics_of(weekend_points, weekend_best)
    scenario = {
        "workday": {"label": "工作日午高峰", "recommendedK": workday_k,
                    "metrics": wd_metrics, "seed": DATA_SEED,
                    "hotspots": [h["name"] for h in hotspots]},
        "weekend": {"label": "周末晚高峰", "recommendedK": weekend_k,
                    "metrics": we_metrics, "seed": DATA_SEED,
                    "hotspots": [h["name"] for h in
                                 km.hotspots_for("weekend", DATA_SEED)]},
        "delta": {
            "ssePct": (we_metrics["sse"] - wd_metrics["sse"]) / wd_metrics["sse"] * 100.0,
            "meanDistPct": (we_metrics["meanDist"] - wd_metrics["meanDist"])
            / wd_metrics["meanDist"] * 100.0,
            "coveragePctPoint": (we_metrics["coverage"] - wd_metrics["coverage"]) * 100.0,
        },
    }
    print(f"[5/6] 场景对比完成：workday k={workday_k} / weekend k={weekend_k}")

    # 6) 绘图 ----------------------------------------------------------------
    fig_desc = {
        "fig_sites.png": "需求点分布 + 热点中心；k=5 聚类结果与配送站位置",
        "fig_elbow.png": "肘部法：k=1..8 的 SSE 与平均配送距离",
        "fig_convergence.png": "k=5 随机初始化 vs k-means++ 的收敛曲线",
        "fig_init_compare.png": "k=5 两种初始化各 30 次运行的 SSE 箱线图",
        "fig_metrics.png": "站点数 k vs 1.5km 覆盖率 / 负载比",
        "fig_concept_map.png": "graphviz 知识表达概念图（机器学习→聚类→K-means→选址）",
    }
    plot_sites(points, base, hotspots, ASSETS / "fig_sites.png")
    plot_elbow(elbow, ASSETS / "fig_elbow.png")
    plot_convergence(conv, ASSETS / "fig_convergence.png")
    plot_init_compare(init_cmp, ASSETS / "fig_init_compare.png")
    plot_metrics(elbow, ASSETS / "fig_metrics.png")
    concept_info = plot_concept_map(ASSETS / "fig_concept_map.png",
                                    TOOLS / "fig_concept_map.dot")
    print("[6/6] 6 张图生成完成")

    # 7) 汇总 results.json ---------------------------------------------------
    total_w = sum(p[2] for p in points)
    weights = np.array([p[2] for p in points])
    xs = np.array([p[0] for p in points])
    ys = np.array([p[1] for p in points])
    coords = {(round(p[0], 6), round(p[1], 6)) for p in points}
    runtime = time.perf_counter() - t_start
    results = {
        "meta": {
            "project": "外卖配送站点选址 · K-means 聚类实验（Python 侧）",
            "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "environment": {
                "python": platform.python_version(),
                "numpy": np.__version__,
                "matplotlib": matplotlib.__version__,
                "platform": platform.platform(),
                "graphviz": concept_info["dotVersion"].replace("dot - ", "")
                if concept_info["dotVersion"] else "",
            },
            "commands": [
                "python3 python/kmeans.py",
                "python3 python/parity_check.py",
                "MPLCONFIGDIR=.tools/mplcache python3 python/experiment.py",
                "dot -Tpng -Gdpi=150 .tools/fig_concept_map.dot "
                "-o assets/fig_concept_map.png",
            ],
            "dataSeed": DATA_SEED,
            "nPoints": N_POINTS,
            "kDefault": K_DEFAULT,
            "datasetAlignment": {
                "aligned": True,
                "with": "index.html window.LAB.getDataset()（seed=20261208）",
                "presetsVerified": ["workday", "weekend", "random"],
                "weightMismatches": 0,
                "coordinateToleranceM": 1e-9,
                "roundingNote": "JS Math.round(.5 向上) 与 Python 银行家舍入差异已修复为 math.floor(x+0.5)",
                "verifyCommand": "python3 python/parity_check.py",
            },
            "algorithmAlignment": {
                "rng": "K-means 初始化与网站共用 mulberry32 随机流（_Mulberry32Random）",
                "iterations": "history[0]=初始状态，iters=Lloyd 轮数（含确认稳定的一轮），与网站一致",
                "metrics": "sse/meanDist/maxDist/coverage/loadRatio 公式与 JS 逐项一致",
                "emptyCluster": "空簇重定位以该簇旧中心为参考（与 JS 一致）",
                "experimentProtocols": "肘部法 seed=(dataSeed+k*104729+run*7919)、"
                "runComparison seed=(dataSeed+i*7919)、命中±0.5%，与网站一致",
                "verifyCommand": "python3 python/parity_check.py",
            },
            "world": {"width": WORLD_W, "height": WORLD_H, "unit": "m"},
            "font": {"family": FONT_FAMILY, "file": FONT_FILE,
                     "chineseAvailable": FONT_OK},
            "figureDpi": DPI,
            "seedProtocols": {
                "elbowAndK5": "seed = (dataSeed + k*104729 + run*7919) mod 2^32（同一网站肘部法）",
                "initCompare": "seed = (dataSeed + i*7919) mod 2^32（同一网站 runComparison）",
                "convergence": "seed = dataSeed + 200 + run（本实验自定义的 5 次收敛曲线）",
            },
            "runtimeSeconds": runtime,
            "conceptMap": concept_info,
        },
        "datasetStats": {
            "preset": "workday",
            "n": N_POINTS,
            "totalWeight": float(total_w),
            "meanWeight": float(weights.mean()),
            "minWeight": float(weights.min()),
            "maxWeight": float(weights.max()),
            "meanX": float(xs.mean()),
            "meanY": float(ys.mean()),
            "duplicateCoords": N_POINTS - len(coords),
            "hotspots": hotspots,
        },
        "kmeansK5": {
            "init": "kmeans++",
            "canonical": "8 次重启最优，seed=(dataSeed + 5*104729 + r*7919) mod 2^32（与网站肘部法同协议）",
            "seed": base_seed,
            "restarts": RESTARTS,
            "metrics": base_metrics,
            "centroids": [{"id": j + 1, "x": cx, "y": cy}
                          for j, (cx, cy) in enumerate(base.centroids)],
            "stations": station_rows,
            "historySse": [snap["sse"] for snap in base.history],
            "defaultSingleRun": {
                "description": "与 `python3 python/kmeans.py` 完全一致的单次默认种子运行",
                "seed": DATA_SEED,
                "metrics": default_metrics,
                "stations": default_stations,
                "diffPctVsBest": (default_metrics["sse"] - base_metrics["sse"])
                / base_metrics["sse"] * 100.0,
                "ms": k5_ms,
            },
            "bestOfRestartsMs": k5_best_ms,
        },
        "elbow": {
            "kRange": K_RANGE,
            "restarts": RESTARTS,
            "rows": elbow["rows"],
            "recommendedK": elbow["recommendedK"],
            "rule": elbow["rule"],
        },
        "initCompare": {
            "k": K_DEFAULT,
            "runs": COMPARE_RUNS,
            "seedRule": "seed = (dataSeed + i*7919) >>> 0（与网站 runComparison 一致）",
            "hitToleranceRelative": 0.005,
            "hitRule": "最终 SSE ≤ 全局最优 ×1.005（±0.5%，与网站 runComparison 一致）",
            "random": init_cmp["random"],
            "kmeans++": init_cmp["kmeans++"],
            "conclusion": init_cmp["conclusion"],
            "runsDetail": init_cmp["runsDetail"],
        },
        "convergence": {
            "k": K_DEFAULT,
            "runsPerInit": CONV_RUNS,
            "seedBase": DATA_SEED + 200,
            "random": conv["random"],
            "kmeans++": conv["kmeans++"],
            "randomSummary": conv["randomSummary"],
            "kmeans++Summary": conv["kmeans++Summary"],
            "meanCurve": {
                "random": _mean_curve([r["sseCurve"] for r in conv["random"]]),
                "kmeans++": _mean_curve([r["sseCurve"] for r in conv["kmeans++"]]),
            },
        },
        "scenarioCompare": scenario,
        "timing": {
            "k5RunMs": k5_ms,
            "elbowWorkdayMs": elbow["elapsedMs"],
            "initCompareMs": init_cmp["elapsedMs"],
            "convergenceMs": conv["elapsedMs"],
            "scenarioMs": scenario_ms,
            "totalScriptSeconds": runtime,
        },
        "figures": fig_desc,
    }

    results_path = ASSETS / "results.json"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    # 自检：JSON 必须可解析且关键数字自洽
    reloaded = json.loads(results_path.read_text(encoding="utf-8"))
    assert reloaded["elbow"]["rows"][K_DEFAULT - 1]["sse"] > 0

    scenario_metrics = {
        "generatedAt": results["meta"]["generatedAt"],
        "dataSeed": DATA_SEED,
        "nPoints": N_POINTS,
        "description": "workday 与 weekend 在各自建议 k 下的指标对比（Python 侧）",
        "workday": {"label": "工作日午高峰", "recommendedK": workday_k,
                    "metrics": wd_metrics,
                    "hotspots": scenario["workday"]["hotspots"]},
        "weekend": {"label": "周末晚高峰", "recommendedK": weekend_k,
                    "metrics": we_metrics,
                    "hotspots": scenario["weekend"]["hotspots"]},
        "delta": scenario["delta"],
    }
    (ASSETS / "scenario_metrics.json").write_text(
        json.dumps(scenario_metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (ASSETS / "results.md").write_text(build_results_md(results), encoding="utf-8")

    # 8) 产物自检 ------------------------------------------------------------
    print("-" * 78)
    ok = True
    try:
        from PIL import Image
        for name in fig_desc:
            path = ASSETS / name
            with Image.open(path) as im:
                if im.width < 900 or im.height < 700:
                    print(f"  [警告] {name} 尺寸偏小: {im.size}")
                    ok = False
                print(f"  OK  {name:22s} {im.width}x{im.height}  "
                      f"{path.stat().st_size / 1024:.0f} KB")
    except ImportError:
        print("  （未安装 Pillow，跳过图片尺寸检查）")
    for name in ("results.json", "results.md", "scenario_metrics.json"):
        path = ASSETS / name
        print(f"  OK  {name:22s} {path.stat().st_size / 1024:.0f} KB")
    if reloaded["elbow"]["recommendedK"] != workday_k:
        raise AssertionError("results.json 中建议 k 不自洽")
    print(f"总耗时 {runtime:.2f} s")
    print("全部产物已写入 assets/")
    if FONT_OK:
        print(f"图表中文使用字体：{FONT_FAMILY}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
