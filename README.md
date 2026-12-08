# 外卖配送站点选址 · K-means 聚类实验

> 人工智能导论 · 第 5 章机器学习实验四：用**一种非神经网络算法（K-means 聚类）**回答「外卖配送站开在哪，骑手跑得最少？」
>
> 作者：翟富凯（学号 259680112） · 课程：人工智能导论 · 2026 年 12 月

单文件交互演示网站 + 纯标准库从零实现 + 可复现实验，全部代码与数据都在本仓库。

![网站整页截图](screenshot.png)

## 这是什么

外卖平台需要在城市里选若干「配送站/前置仓」，让骑手从站点出发覆盖全部订单。项目把每个订单热区抽象成二维平面上的**带权需求点**（权 = 每小时订单量），用 **K-means** 把需求点聚成 k 簇，**簇中心即候选站点**，簇内订单由该站配送，目标是最小化订单量加权的平方距离。

- **演示网站**：[`index.html`](index.html)（单文件、零依赖、零网络请求，双击即可运行）
- **从零实现**：[`python/kmeans.py`](python/kmeans.py)（只用 `random` + `math`，加权 K-means + 加权 k-means++，核心算法约 75 行）
- **实验脚本**：[`python/experiment.py`](python/experiment.py)（生成 6 张论文图与全部实验数字）
- **实验报告**：[`report/外卖配送站点选址实验报告.docx`](report/外卖配送站点选址实验报告.docx)（另含 [Markdown 源文](report/外卖配送站点选址实验报告.md)）

## 快速开始

```bash
# 1) 演示网站：直接双击 index.html，或本地起服务
python3 -m http.server 8080        # 然后访问 http://localhost:8080

# 2) Python 命令行演示（纯标准库，不需要装任何依赖）
python3 python/kmeans.py

# 3) 复现全部实验图表（需要 numpy + matplotlib）
python3 python/experiment.py       # 产物输出到 assets/

# 4) 校验两套实现的数据一致性
python3 python/parity_check.py
```

## 网站功能

| 模块 | 说明 |
| --- | --- |
| 城市地图 | Canvas 实时渲染 6 km × 4 km 城市；500 m 网格、主干道、河流示意、热点标注 |
| 需求数据 | 240 个带权需求点，内置「工作日午高峰 / 周末晚高峰 / 随机热点」三个场景，`?seed=` 可复现 |
| 算法演示 | 加权 K-means（Lloyd 迭代）+ 加权 k-means++，逐轮动画回放，可暂停/单步/重置 |
| 实时指标 | 加权 SSE、平均/最大配送距离、1.5 km 覆盖率、负载比、迭代次数与计算耗时 |
| 站点视图 | 站点钉大小随负载变化、悬停查看详情、需求点到所属站点连线开关、各站点负载条形图 |
| 对比实验 | 随机初始化 vs k-means++ 各 30 次的 SSE 分组柱状图（平均 SSE 降低 12.9%，最差解改善 35.3%） |
| 教学面板 | 三步迭代说明、目标函数与加权质心公式、手写 SVG 收敛曲线与肘部法曲线 |

## 算法（最小实现）

需求点 `(xᵢ, yᵢ)` 带权重 `wᵢ`（单量/小时），目标是

```
J = Σᵢ wᵢ · ‖xᵢ − μ_{cᵢ}‖²
```

Lloyd 迭代三步：

1. **初始化**：加权 k-means++ —— 首点按 `wᵢ` 抽样，之后每个中心按 `∝ wᵢ·D(xᵢ)²` 抽样；
2. **分配**：每个点归到最近的簇中心（用平方距离比较，不开方）；
3. **更新**：加权质心 `μⱼ = Σwᵢxᵢ / Σwᵢ`，空簇重定位到最远点；

当分配结果不再变化或达到 100 轮时停止。复杂度 `O(N·k·T·d)`，本项目 N=240、k≤8、d=2，单次运行在浏览器里约 0.1~0.3 ms、Python（含每轮历史快照）约 2.4 ms。

工程优化：平方距离代替欧氏距离、分配稳定判定提前收敛、k-means++ 降低坏初始化、计算与动画解耦、`Float64Array` 累积、设备像素比自适应 Canvas、手写 SVG 图表（不引第三方图表库）。

## 实验结果（节选）

数据：workday 场景，N=240、总订单量 4,845 单/h、种子 20261208；每 k 取 8 次 k-means++ 重启的最优解。

| k | 加权 SSE / 1e9 单量·m² | 平均配送距离/m | 1.5 km 覆盖率 | 负载比 |
| --- | --- | --- | --- | --- |
| 3 | 3.371 | 732.6 | 96.9% | 1.845 |
| 4 | 1.910 | 552.1 | 100.0% | 1.678 |
| **5（推荐）** | **1.2005** | **438.4** | **100.0%** | **1.489** |
| 6 | 1.047 | 410.8 | 100.0% | 1.313 |
| 8 | 0.864 | 368.1 | 100.0% | 1.404 |

- **k=5** 是覆盖率、配送距离与负载均衡的折中点（k=5→6 的 SSE 边际收益降至 12.8%，低于 20% 的拐点阈值）。
- **初始化策略**（k=5，各 30 次）：k-means++ 平均 SSE 比随机初始化低 **12.9%**，最差解改善 **35.3%**，标准差缩小 **68.2%**；命中"±0.5% 接近最优"的比例 28/30 vs 24/30。迭代次数两者接近（8.0 vs 7.9），k-means++ 的优势在于解更稳、坏解更少。
- **场景迁移**：周末晚高峰的最佳 k 为 4，与工作日的 5 不同；同一套流程需按场景重新聚类。
- 网站与 Python 两套实现使用同一条 mulberry32 随机流：数据集**逐点一致**、同 seed 下聚类结果**逐位一致**（`python3 python/parity_check.py` 可验证）；网站截图中的指标（SSE 1.2018e9、438.5 m、11 次迭代）与 Python 单次运行完全相同。

完整实验图：[需求分布与选址](assets/fig_sites.png) · [肘部法](assets/fig_elbow.png) · [收敛曲线](assets/fig_convergence.png) · [初始化对比](assets/fig_init_compare.png) · [k 与覆盖率/负载](assets/fig_metrics.png) · [知识表达概念图](assets/fig_concept_map.png)

## 目录结构

```
.
├── index.html                    # 单文件交互演示网站（零依赖）
├── screenshot.png                # README 截图
├── assets/                       # 实验图与结果数据（fig_*.png / results.json / results.md）
├── python/
│   ├── kmeans.py                 # 从零实现的加权 K-means（纯标准库）
│   ├── experiment.py             # 复现全部实验图表
│   ├── parity_check.py           # JS/Python 数据一致性校验
│   └── requirements.txt
├── report/                       # 实验报告（docx 提交版 + Markdown 源文 + 生成脚本）
├── docs/
│   ├── SPEC.md                   # 项目设计规格说明书
│   └── knowledge-map.md          # 知识表达系统（概念图 + 三层结构）
├── qa/                           # 独立 QA 报告与测试脚本
├── tools/                        # 截图/无头浏览器工具（BiDi，可复现截图）
└── LICENSE
```

## 部署到 GitHub Pages

仓库是纯静态站点，两种方式任选：

1. **仓库根目录**：Settings → Pages → Source 选 `Deploy from a branch`，Branch 选 `main` + `/ (root)`；
2. 或用任意静态服务器托管 `index.html`。

## 复现截图（可选）

```bash
# 需要系统装有 Firefox（snap 版即可）；工具为纯标准库 + Pillow
python3 tools/screenshot.py
```

## 关于 AI 辅助与知识表达

项目在 AI 辅助下完成了「概念层 → 方法层 → 实现层」的知识表达：先画出“机器学习 → 监督/无监督 → 聚类 → K-means → 站点选址”的概念图（[docs/knowledge-map.md](docs/knowledge-map.md)），再把每个概念落到目标函数、伪代码与可运行代码。报告第 7 章记录了 AI 辅助过程中被人工纠正的具体错误（例如加权质心写成算术平均、动画与计算耦合导致卡顿等）。

## 参考

- 课程实验室：[人工智能导论 · 机器学习实验室](https://relumeow.top/AIIntroduceCourse/ch5-ml/index.html)
- MacQueen, J. (1967). Some methods for classification and analysis of multivariate observations.
- Arthur, D., & Vassilvitskii, S. (2007). k-means++: The advantages of careful seeding.
- Lloyd, S. P. (1982). Least squares quantization in PCM.
- 报告参考文献见 [`report/外卖配送站点选址实验报告.md`](report/外卖配送站点选址实验报告.md)。

## License

[MIT](LICENSE)
