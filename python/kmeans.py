#!/usr/bin/env python3
"""加权 K-means 聚类：纯标准库从零实现（外卖配送站点选址实验）。

用途
----
本文件是"人工智能导论"课程实践项目的外卖配送站点选址实验的核心算法实现。
需求点被抽象为二维平面上的带权点 ``(x, y, w)``（w = 每小时订单量），
用加权 K-means（Lloyd 迭代）把需求点聚成 k 簇，簇中心即候选配送站。
核心算法只依赖 ``random`` 与 ``math`` 两个标准库（``random`` 仅用于类型标注），
随机源与网站 JS 的 mulberry32 逐位一致，便于 JS/Python 跨语言对拍，不依赖 numpy。

运行方式
--------
    python3 python/kmeans.py

默认输出 workday 场景（N=240、k=5、k-means++、seed=20261208）的
站点坐标、各站订单量、SSE / 平均距离 / 覆盖率 / 负载比 / 耗时，
以及一张 60×24 的 ASCII 地图（需求点用 ``.``，站点用 ``S``）。

作为模块使用::

    import kmeans
    pts = kmeans.generate_dataset("workday", n=240, seed=20261208)
    result = kmeans.kmeans(pts, k=5, init="kmeans++", seed=20261208)
    result.sse, result.centroids, result.assign
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

#: 需求点：``(x, y, w)``，x/y 单位米（坐标原点在左上角，y 轴向下即向南），w 为每小时订单量
Point = tuple[float, float, float]
#: 二维中心点：``(x, y)``
Center = tuple[float, float]

#: 城市世界尺寸（米），与 SPEC §2.2 一致：宽 6000 m × 高 4000 m
WORLD_W: float = 6000.0
WORLD_H: float = 4000.0
#: 预置数据集的点数（SPEC §2.2：N = 240）
N_POINTS: int = 240
#: 默认随机种子（SPEC §2.2）
DEFAULT_SEED: int = 20261208

#: 预置场景热点：x/y 为热点中心（米），sigma 为高斯采样标准差（米），
#: share 为抽签占比，wfactor 为单量系数（与 SPEC §2.2 完全一致）
PRESETS: dict[str, dict] = {
    "workday": {
        "label": "工作日午高峰",
        "hotspots": [
            {"name": "中央商务区", "x": 2200.0, "y": 1500.0, "sigma": 430.0,
             "share": 0.30, "wfactor": 1.00},
            {"name": "大学城", "x": 4600.0, "y": 1050.0, "sigma": 380.0,
             "share": 0.22, "wfactor": 0.85},
            {"name": "老城区", "x": 1500.0, "y": 3050.0, "sigma": 350.0,
             "share": 0.18, "wfactor": 0.90},
            {"name": "高新园区", "x": 4750.0, "y": 3000.0, "sigma": 300.0,
             "share": 0.16, "wfactor": 1.05},
            {"name": "交通枢纽", "x": 3200.0, "y": 2300.0, "sigma": 260.0,
             "share": 0.14, "wfactor": 0.80},
        ],
    },
    "weekend": {
        "label": "周末晚高峰",
        "hotspots": [
            {"name": "东湖居住区", "x": 4500.0, "y": 1400.0, "sigma": 520.0,
             "share": 0.30, "wfactor": 0.90},
            {"name": "西城居住区", "x": 1400.0, "y": 2500.0, "sigma": 500.0,
             "share": 0.28, "wfactor": 0.95},
            {"name": "南苑新区", "x": 3000.0, "y": 3300.0, "sigma": 380.0,
             "share": 0.22, "wfactor": 0.85},
            {"name": "北岸社区", "x": 2600.0, "y": 800.0, "sigma": 320.0,
             "share": 0.20, "wfactor": 1.10},
        ],
    },
    "random": {"label": "随机热点", "hotspots": None},
}


# ---------------------------------------------------------------------------
# 结果结构与数据生成（数据生成镜像 SPEC §2.2 / §2.8 的 mulberry32 语义）
# ---------------------------------------------------------------------------


@dataclass
class Result:
    """一次完整 K-means 运行的结果。

    属性
    ----
    centroids: 簇中心列表 ``[(x, y), ...]``（米）
    assign: 每个需求点被分配到的簇下标
    sse: 加权平方误差和 ``Σ w_i·d_i²``（单位：单量·m²）
    iters: 实际迭代次数（1 ~ max_iter）
    history: 每轮快照，含 iter / centroids / assign 与 §2.4 全部指标
    empty_relocations: 空簇重定位事件数
    init: 初始化方式（``"kmeans++"`` 或 ``"random"``）
    k: 簇数
    """

    centroids: list[Center]
    assign: list[int]
    sse: float
    iters: int
    history: list[dict] = field(default_factory=list)
    empty_relocations: int = 0
    init: str = ""
    k: int = 0

    def metrics(self, points: list[Point]) -> dict[str, float]:
        """按最终中心/分配重新计算 §2.4 指标。"""
        return metrics(points, self.centroids, self.assign)


def _imul(a: int, b: int) -> int:
    """32 位整数乘法（等价于 JavaScript ``Math.imul``，只保留低 32 位）。"""
    return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF


def mulberry32(seed: int):
    """返回与 SPEC §2.8 JavaScript 版逐位一致的 mulberry32 均匀随机数生成器。

    返回的函数每次调用产出 ``[0, 1)`` 的浮点数，内部状态为 32 位无符号整数。
    """
    a = seed & 0xFFFFFFFF

    def _next() -> float:
        nonlocal a
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = _imul(a ^ (a >> 15), a | 1)
        t = (t ^ ((t + _imul(t ^ (t >> 7), t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    return _next


class _Mulberry32Random:
    """把 :func:`mulberry32` 包装成 ``random.Random`` 风格的最小接口。

    网站 JS 的 K-means 初始化与数据生成共用同一种 mulberry32 随机流；Python 侧
    使用本适配器后，``kmeans(..., seed=s)`` 与 JS ``kmeans(..., seed=s)`` 从同一个
    初始中心出发，便于跨语言对拍。仅实现算法内部用到的 ``random()`` / ``randrange()``。
    """

    def __init__(self, seed: int) -> None:
        self._next = mulberry32(seed)

    def random(self) -> float:
        return self._next()

    def randrange(self, n: int) -> int:
        return min(n - 1, int(self._next() * n))


def js_round(x: float) -> int:
    """JavaScript ``Math.round`` 语义：恰好 .5 时一律向上取整（远离零）。

    Python 内置 ``round`` 采用"银行家舍入"（.5 取偶），与 JS 不一致；
    数据生成中的单量取整必须用本函数才能与网站逐点对齐。
    """
    return math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5)


def _gauss_pair(rng) -> tuple[float, float]:
    """Box-Muller 变换：成对消费两个均匀随机数，返回两个独立标准正态样本。"""
    u1 = max(rng(), 1e-12)
    u2 = rng()
    radius = math.sqrt(-2.0 * math.log(u1))
    theta = 2.0 * math.pi * u2
    return radius * math.cos(theta), radius * math.sin(theta)


def _random_hotspot_specs(seed: int) -> list[dict]:
    """生成 ``random`` 场景的 5 个热点，与网站 ``randomHotspots(seed)`` 逐位一致。

    与网站一致地使用**独立** RNG 流：``mulberry32((seed ^ 0x9E3779B9) >>> 0)``，
    每个热点依次消费 x / y / sigma / share 四个均匀数，占比再归一化。
    """
    rng = mulberry32((seed ^ 0x9E3779B9) & 0xFFFFFFFF)
    hotspots: list[dict] = []
    raw_weights: list[float] = []
    for i in range(5):
        x = 800.0 + rng() * 4400.0
        y = 700.0 + rng() * 2600.0
        sigma = 250.0 + rng() * 250.0
        raw_weights.append(0.6 + rng())
        hotspots.append({"name": f"随机热点 {i + 1}", "x": x, "y": y,
                         "sigma": sigma, "share": 0.0, "wfactor": 1.0})
    total = 0.0
    for raw in raw_weights:   # 与 JS reduce 相同的从左到右累加顺序
        total += raw
    for h, raw in zip(hotspots, raw_weights):
        h["share"] = raw / total
    return hotspots


def hotspots_for(preset: str = "workday", seed: int = DEFAULT_SEED) -> list[dict]:
    """返回指定场景的热点列表（``random`` 场景按种子现场生成 5 个热点）。"""
    if preset not in PRESETS:
        raise ValueError(f"未知场景 {preset!r}，可选：{', '.join(PRESETS)}")
    if PRESETS[preset]["hotspots"] is not None:
        return [dict(h) for h in PRESETS[preset]["hotspots"]]
    return _random_hotspot_specs(seed)


def generate_dataset(
    preset: str = "workday",
    n: int = N_POINTS,
    seed: int = DEFAULT_SEED,
) -> list[Point]:
    """生成一个预置场景的带权需求点集（SPEC §2.2 语义）。

    生成流程：按热点占比抽签 → 对该热点中心做二维高斯采样（Box-Muller
    成对消费随机数）→ 坐标裁剪到 6000×4000 世界边界 →
    ``base = js_round(8 + 40·u²)``，``w = js_round(clamp(base·wfactor, 3, 50))``，
    u 为同一条 RNG 的下一均匀数。取整使用 JavaScript ``Math.round`` 语义
    （.5 向上），与网站 ``generateDataset`` 逐点一致。

    参数
    ----
    preset: 场景名，``workday`` / ``weekend`` / ``random``
    n: 需求点数量，默认 240
    seed: mulberry32 种子，默认 20261208（与网站一致）

    返回
    ----
    ``list[Point]``，元素为 ``(x, y, w)``。
    """
    hotspots = hotspots_for(preset, seed)   # random 场景用独立 RNG 流，不干扰点采样
    rng = mulberry32(seed)
    cumulative = []
    acc = 0.0
    for h in hotspots:
        acc += h["share"]
        cumulative.append(acc)
    points: list[Point] = []
    for _ in range(n):
        u = rng()
        idx = 0
        while idx < len(cumulative) - 1 and u > cumulative[idx]:
            idx += 1
        h = hotspots[idx]
        zx, zy = _gauss_pair(rng)
        x = min(max(h["x"] + h["sigma"] * zx, 0.0), WORLD_W)
        y = min(max(h["y"] + h["sigma"] * zy, 0.0), WORLD_H)
        u2 = rng()
        base = js_round(8.0 + 40.0 * u2 * u2)
        w = js_round(min(50.0, max(3.0, base * h["wfactor"])))
        points.append((x, y, float(w)))
    return points


# ===========================================================================
# 核心算法（SPEC §3.1：以下核心函数不含 docstring/注释共 ≤ 80 行）
# ===========================================================================


def _sqdist(a, b):
    """两点平方欧氏距离（迭代中比较不 sqrt，省开销）。"""
    return (a[0] - b[0]) * (a[0] - b[0]) + (a[1] - b[1]) * (a[1] - b[1])


def _weighted_choice(weights, rng):
    """按权重随机返回一个下标（与网站 JS 相同的单次随机数 + 前缀和抽样）。"""
    total = 0.0
    for w in weights: total += w
    if total <= 0: return rng.randrange(len(weights))
    r, acc = rng.random() * total, 0.0
    for i, w in enumerate(weights):
        acc += w
        if r < acc: return i
    return len(weights) - 1


def kmeans_pp_init(points: list[Point], k: int,
                   rng: random.Random | _Mulberry32Random) -> list[Center]:
    """加权 k-means++ 初始化（SPEC §2.3）。

    第 1 个中心按权重 ``w_i`` 抽样；之后每个新中心按 ``∝ w_i·D(x_i)²``
    抽样，D 为到最近已选中心的距离（加权版本，非标准均匀版）。
    """
    centers = [points[_weighted_choice([p[2] for p in points], rng)][:2]]
    d2 = [_sqdist(p, centers[0]) for p in points]
    for _ in range(1, k):
        weights = [p[2] * d for p, d in zip(points, d2)]
        centers.append(points[_weighted_choice(weights, rng)][:2])
        d2 = [min(d, _sqdist(p, centers[-1])) for p, d in zip(points, d2)]
    return centers


def assign_points(points: list[Point], centroids: list[Center]) -> list[int]:
    """分配步：每个点取平方距离最近的簇中心，返回分配下标列表。"""
    return [min(range(len(centroids)), key=lambda j: _sqdist(p, centroids[j])) for p in points]


def update_centroids(points: list[Point], assign: list[int], k: int,
                     old_centroids: list[Center] | None = None) -> list[Center]:
    """更新步：加权质心 ``μ_j = Σw_i·x_i / Σw_i``，并把空簇重定位到最远点。

    ``old_centroids`` 为上一轮中心；空簇重定位取"距该簇旧中心最远的需求点"
    （与网站 JS 完全一致）。省略时退化为距其所属簇当前中心最远的点。
    """
    sx, sy, sw = [0.0] * k, [0.0] * k, [0.0] * k
    for (x, y, w), c in zip(points, assign):
        sx[c] += w * x; sy[c] += w * y; sw[c] += w
    centers = [(sx[j] / sw[j], sy[j] / sw[j]) if sw[j] else (0.0, 0.0) for j in range(k)]
    moved: set[int] = set()
    for j in range(k):
        if sw[j]: continue
        i = max((i for i in range(len(points)) if i not in moved),
                key=lambda i: _sqdist(points[i], old_centroids[j] if old_centroids
                                      else centers[assign[i]]), default=-1)
        if i >= 0: centers[j] = points[i][:2]; moved.add(i)
    return centers


def kmeans(points: list[Point], k: int, init: str = "kmeans++",
           seed: int = 0, max_iter: int = 100) -> Result:
    """完整 Lloyd 迭代：初始化 → 分配/更新交替 → 分配稳定或达到 max_iter 停止。

    迭代计数与快照语义与网站 JS 一致：``history[0]`` 为初始中心与初始分配，
    ``history[t]``（t=1..T）为第 t 轮"分配 + 更新"后的结果；连续两轮分配不变
    即停止，因此 ``iters == len(history) - 1``。

    参数
    ----
    points: 带权需求点 ``(x, y, w)``
    k: 簇数（要求 1 ≤ k ≤ N）
    init: ``"kmeans++"``（默认）或 ``"random"``
    seed: 随机种子（固定种子可复现；与网站 JS 使用同一条 mulberry32 随机流）
    max_iter: 最大迭代次数

    返回
    ----
    :class:`Result`，含中心、分配、SSE、迭代次数与逐步快照 history。
    """
    if not 1 <= k <= len(points):
        raise ValueError(f"需要 1 <= k <= N={len(points)}，收到 k={k}")
    rng = _Mulberry32Random(seed)
    if init == "kmeans++":
        centers = kmeans_pp_init(points, k, rng)
    elif init == "random":
        idx = list(range(len(points)))
        for i in range(len(idx) - 1, 0, -1):
            j = int(rng.random() * (i + 1))
            idx[i], idx[j] = idx[j], idx[i]
        centers = [points[i][:2] for i in idx[:k]]
    else:
        raise ValueError("init 必须为 'kmeans++' 或 'random'")
    assign = assign_points(points, centers)
    history = [{"iter": 0, "centroids": centers, "assign": assign, **metrics(points, centers, assign)}]
    empty, prev = 0, None
    for it in range(1, max_iter + 1):
        assign = assign_points(points, centers)
        converged, prev = prev is not None and assign == prev, assign
        empty += k - len(set(assign))
        centers = update_centroids(points, assign, k, centers)
        history.append({"iter": it, "centroids": centers, "assign": assign, **metrics(points, centers, assign)})
        if converged: break
    return Result(centroids=centers, assign=assign, sse=history[-1]["sse"],
                  iters=len(history) - 1, history=history, empty_relocations=empty, init=init, k=k)


def metrics(dataset: list[Point], centroids: list[Center],
            assign: list[int]) -> dict[str, float]:
    """按 SPEC §2.4 计算指标，键名与网站 JS 完全一致（camelCase）。

    返回 ``{sse, meanDist, maxDist, coverage, loadRatio}``：
    SSE 单位单量·m²；meanDist/maxDist 单位为米；
    coverage 为配送距离 ≤ 1500 m 的订单量占比；loadRatio 为最大/平均站点负载。
    距离用 ``sqrt(dx²+dy²)`` 计算，与网站 JS 的 ``Math.sqrt(sqDist)`` 同序。
    """
    total_w = sse = sum_wd = max_d = covered = 0.0
    loads = [0.0] * len(centroids)
    for (x, y, w), c in zip(dataset, assign):
        dx, dy = x - centroids[c][0], y - centroids[c][1]
        d = math.sqrt(dx * dx + dy * dy)
        sse += w * d * d
        sum_wd += w * d
        total_w += w
        max_d = max(max_d, d); covered += w if d <= 1500.0 else 0.0
        loads[c] += w
    mean_load = total_w / len(centroids) if centroids else 0.0
    return {"sse": sse, "meanDist": sum_wd / total_w if total_w else 0.0,
            "maxDist": max_d, "coverage": covered / total_w if total_w else 0.0,
            "loadRatio": max(loads) / mean_load if mean_load else 1.0}


# ===========================================================================
# 辅助统计 / 命令行演示（不属于核心算法行数统计）
# ===========================================================================


def cluster_stats(points: list[Point], centroids: list[Center],
                  assign: list[int]) -> list[dict]:
    """返回各簇（站点）的负载、服务点数、平均配送距离与负载占比。"""
    stats = [{"id": j, "load": 0.0, "count": 0, "sumWD": 0.0} for j in range(len(centroids))]
    for (x, y, w), c in zip(points, assign):
        d = math.hypot(x - centroids[c][0], y - centroids[c][1])
        stats[c]["load"] += w
        stats[c]["count"] += 1
        stats[c]["sumWD"] += w * d
    total = sum(s["load"] for s in stats) or 1.0
    for j, s in enumerate(stats):
        s["meanDist"] = s["sumWD"] / s["load"] if s["load"] else 0.0
        s["share"] = s["load"] / total
        del s["sumWD"]
    return stats


def ascii_map(points: list[Point], centroids: list[Center],
              width: int = 60, height: int = 24) -> str:
    """把需求点（``.``）与站点（``S``）画成 width×height 的 ASCII 地图。"""
    grid = [[" "] * width for _ in range(height)]

    def cell(x: float, y: float) -> tuple[int, int]:
        col = min(width - 1, max(0, int(x / WORLD_W * width)))
        row = min(height - 1, max(0, int(y / WORLD_H * height)))
        return row, col

    for (x, y, _w) in points:
        row, col = cell(x, y)
        if grid[row][col] == " ":
            grid[row][col] = "."
    for (x, y) in centroids:
        row, col = cell(x, y)
        grid[row][col] = "S"
    return "\n".join("".join(line) for line in grid)


def _main() -> None:
    """命令行自测入口：workday / N=240 / k=5 / k-means++ / seed=20261208。"""
    import time

    points = generate_dataset("workday", N_POINTS, DEFAULT_SEED)
    t0 = time.perf_counter()
    result = kmeans(points, k=5, init="kmeans++", seed=DEFAULT_SEED)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    stats = cluster_stats(points, result.centroids, result.assign)
    m = result.metrics(points)

    total_w = sum(p[2] for p in points)
    print("=" * 74)
    print("加权 K-means 配送站选址 · 命令行演示")
    print(f"场景: workday(工作日午高峰)  N={len(points)}  k={result.k}  "
          f"init={result.init}  seed={DEFAULT_SEED}  总单量={total_w:.0f}/h")
    print("=" * 74)
    for s in stats:
        x, y = result.centroids[s["id"]]
        print(f"S{s['id'] + 1}  (x={x:.0f} m, y={y:.0f} m)  "
              f"距左上角：东 {x / 1000:.2f} km / 南 {y / 1000:.2f} km")
        print(f"     订单量 {s['load']:.0f} 单/h · 服务点 {s['count']} 个 · "
              f"平均距离 {s['meanDist']:.1f} m · 负载占比 {s['share'] * 100:.1f}%")
    print("-" * 74)
    print(f"SSE = {m['sse']:.4e} 单量·m² ({m['sse'] / 1e6:.3f} 单量·km²)")
    print(f"平均配送距离 = {m['meanDist']:.1f} m   最大配送距离 = {m['maxDist']:.1f} m")
    print(f"1.5km 覆盖率 = {m['coverage'] * 100:.2f}%   负载比(max/mean) = {m['loadRatio']:.3f}")
    print(f"迭代次数 = {result.iters}   空簇重定位 = {result.empty_relocations} 次"
          f"   纯计算耗时 = {elapsed_ms:.2f} ms")
    print("-" * 74)
    print("ASCII 地图（60×24，'.'=需求点，'S'=配送站，上方为北）")
    print("+" + "-" * 60 + "+")
    for line in ascii_map(points, result.centroids).splitlines():
        print("|" + line + "|")
    print("+" + "-" * 60 + "+")


if __name__ == "__main__":
    _main()
