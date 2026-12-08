# 项目规格说明书 · 外卖配送站点选址（K-means 聚类）

> 本文件是全队唯一的设计契约。所有成员实现时必须遵守本文件中的坐标、数据、算法、接口与文案约定。
> 项目目标：完成"人工智能导论"第 5 章机器学习实验四的课程实践——用 **一种非神经网络算法（K-means 聚类）** 解决"外卖配送站点选址"问题，交付 **单文件交互演示网站 + 从零实现 Python 实验 + 实验报告（docx）+ GitHub 仓库**。

## 0. 一句话背景

外卖平台需要在城市中选若干"配送站/前置仓"，让骑手从站点出发覆盖全部订单需求。我们把每个订单热区抽象成二维平面上的**带权需求点**（权 = 每小时订单量），用 **K-means 聚类** 把需求点聚成 k 簇，簇中心即候选站点，簇内订单由该站配送。目标是最小化"订单量加权的平方距离"。

## 1. 仓库结构与归属（禁止越界写别人的文件）

```
12.8/                          # 仓库根（当前工作目录）
├── index.html                 # 演示网站（单文件，纯 HTML/CSS/JS，无任何外部依赖）  ← site-dev
├── README.md                  # 仓库说明                                                   ← Lead
├── LICENSE                    # MIT                                                          ← Lead
├── .gitignore                 # 忽略 .tools/ report/build/ 等                              ← Lead
├── .nojekyll                  # GitHub Pages 用                                              ← Lead
├── assets/                    # 全部报告图片（唯一图片目录）
│   ├── fig_sites.png          # Python：需求分布 + 选址结果                                 ← ml-python
│   ├── fig_elbow.png          # Python：肘部法                                               ← ml-python
│   ├── fig_convergence.png    # Python：收敛曲线                                             ← ml-python
│   ├── fig_init_compare.png   # Python：初始化策略对比                                       ← ml-python
│   ├── fig_metrics.png        # Python：站点数 vs 覆盖率/负载                                ← ml-python
│   ├── fig_concept_map.png    # Python/graphviz：知识表达概念图                              ← ml-python
│   ├── results.json           # Python：全部实验数字（供报告引用）                            ← ml-python
│   ├── fig_site_overview.png  # 网站整页截图                                                 ← Lead（截图管线）
│   ├── fig_site_clusters.png  # 地图局部截图（聚类结果 + 指标）                              ← Lead
│   └── fig_site_compare.png   # 初始化对比面板截图                                            ← Lead
├── python/                    # 从零实现 + 实验脚本
│   ├── kmeans.py              # 纯 Python（只用标准库）从零实现，可 CLI 运行                  ← ml-python
│   ├── experiment.py          # 生成 assets/fig_*.png 与 results.json                        ← ml-python
│   └── requirements.txt       # numpy/matplotlib（仅实验画图用，核心算法零依赖）              ← ml-python
├── report/
│   ├── 外卖配送站点选址实验报告.md      # 报告源文（Markdown，含图/表/代码）        ← report-writer
│   ├── make_report_docx.py              # 生成 docx（python-docx）                     ← report-writer
│   └── 外卖配送站点选址实验报告.docx    # 最终提交文档（生成物，入库）               ← report-writer
├── docs/
│   ├── SPEC.md                # 本文件                                                       ← Lead
│   └── knowledge-map.md       # 知识表达系统（概念图 + 三层知识结构说明）                     ← report-writer
├── qa/                        # 独立验证脚本与报告                                          ← qa-reviewer
│   ├── test_site.mjs          # 浏览器端自动测试（Playwright）                              ← qa-reviewer
│   ├── test_python.py         # Python 与 JS 算法对拍                                       ← qa-reviewer
│   └── QA-REPORT.md           # 发现的问题与结论                                            ← qa-reviewer
└── tools/                     # 可复现的截图/构建脚本（可入库）                              ← Lead
    └── screenshot.py          # Playwright 截图脚本（调用 .tools/ 下的浏览器）
```

工作区根目录就是仓库根目录。`.tools/`（chrome-headless-shell、venv）已列入 .gitignore，**任何人不许提交**。

写文件前先看本表；只写自己归属的文件。发现别人的文件有问题 → 记下来报告给 Lead，不要直接改。

## 2. 演示网站规格（index.html）

### 2.1 总体要求

- **单文件**：所有 CSS/JS 内联；双击 `file://` 可直接运行，也支持 GitHub Pages。
- 不引入任何第三方库、字体、图片外部链接（可用系统字体栈、emoji、内联 SVG）。
- 桌面优先，响应式：≥1180px 双栏；<1180px 单栏。设计基准画布 1440×900 也不出现横向滚动。
- 视觉风格参考课程网站与本课程既往作业：深色科技风（深蓝黑底 + 青色/靛蓝/琥珀点缀），卡片式面板、圆角、细边框、适度发光，数字用 tabular-nums。中文界面。
- 页面性能：冷启动 < 500ms；一次 K-means（240 点、k=8、≤100 次迭代）< 20ms；动画 60fps 流畅。
- 可用键盘操作主按钮（Enter/Space），按钮有 hover/focus 态；颜色对比度可读。
- 所有数字带单位；所有图表有坐标轴刻度和标题。
- 无控制台报错。

### 2.2 数据世界与数据生成（必须与 Python 侧语义一致）

- 世界坐标：**宽 6000 m × 高 4000 m**（x 向右，y 向下即南）。距离使用**欧氏距离**（报告注明简化假设）。
- 每个需求点：`{x, y, w}`，`w` = 每小时订单量（1~50 的整数）。
- 预置场景（切换后重新生成；默认 `workday`）：
  - `workday`（工作日午高峰）热点（x, y, σ, 占比, 单量系数）：
    1. 中央商务区 (2200, 1500, 430, 0.30, 1.0)
    2. 大学城 (4600, 1050, 380, 0.22, 0.85)
    3. 老城区 (1500, 3050, 350, 0.18, 0.9)
    4. 高新园区 (4750, 3000, 300, 0.16, 1.05)
    5. 交通枢纽 (3200, 2300, 260, 0.14, 0.8)
  - `weekend`（周末晚高峰）热点：
    1. 东湖居住区 (4500, 1400, 520, 0.30, 0.9)
    2. 西城居住区 (1400, 2500, 500, 0.28, 0.95)
    3. 南苑新区 (3000, 3300, 380, 0.22, 0.85)
    4. 北岸社区 (2600, 800, 320, 0.20, 1.1)
  - `random`（随机热点）：用种子生成 5 个热点，中心在 [800,5200]×[700,3300] 内均匀采样，σ∈[250,500]，占比按随机权重归一化。
- 点数 **N = 240**。生成方式：按热点占比抽签 → 以该热点中心做二维高斯采样 → 对坐标裁剪到世界边界 → `w = clamp(round(8 + 40*u²) * 单量系数), 3, 50)`，`u` 为同一 RNG 的下一个均匀随机数。
- 随机数用 **mulberry32**（见 §2.8），种子可由 URL `?seed=20261208` 指定（便于截图/复现），默认 20261208。界面提供"重新生成"按钮（种子 +1）与"输入种子"能力可省略。
- 需求点渲染：半径 2.4~3.2px（按 w 轻微变化），未聚类时青色半透明；聚类后按簇着色（8 色调色板，色弱友好）。

### 2.3 算法（必须逐条实现，作为网站灵魂）

核心只用朴素 K-means（Lloyd 迭代）+ k-means++ 初始化。**不许引入 sklearn / 任何库**。

数据与公式：
- 簇中心 μ_j；目标函数 `J = Σ_i w_i · ||x_i − μ_{c_i}||²`（加权 SSE，单位：单量·m²）。
- 加权质心：`μ_j = (Σ_{i∈C_j} w_i x_i) / (Σ_{i∈C_j} w_i)`。
- 空簇处理：把空簇中心重置为"距离其当前中心最远的那个需求点"（保证不空转，记录该事件数供报告提及）。

初始化：
- `random`：从 N 个需求点中无放回随机选 k 个作为初始中心（种子固定）。
- `kmeans++`：第 1 个中心按权重 `w_i` 随机选；之后每个新中心按概率 `∝ w_i · D(x_i)²` 抽样（D 为到最近已选中心距离）。必须实现"加权"版本。

迭代（单次完整运行）：
```
assign: 每个点找最近的中心（用平方距离比较，不 sqrt）
update: 按上式更新中心
if 分配结果与上一轮完全一致 或 迭代数 >= 100: 停止
每次迭代记录快照 history[t] = {centroids, assign, sse, meanDist, maxDist, coverage, loadRatio}
```
- 计算要**与渲染解耦**：点"运行"时先一次性算完（含 history），再按定时器回放，保证动画流畅；回放中显示"第 t / T 次迭代"。
- 收敛判定用分配稳定（比阈值更严格可靠），同时界面显示 SSE 严格不增。
- 必须引入 `k≤N` 校验。

### 2.4 指标定义（JS 与 Python 必须完全一致）

给定一次运行结果：
- `sse = Σ w_i * d_i²`，`d_i = ||x_i − μ_{c_i}||`（米）；报告展示时可换算为 km² 或保留 m²，界面用 `m²` 并省略大数（例如 3.21e9 m² 或 3.21 km²·单量；请在数字卡上写清单位）。
- 平均配送距离 `meanDist = Σ w_i d_i / Σ w_i`（米）。
- 最大配送距离 `maxDist = max_i d_i`（米）。
- 5 分钟覆盖率 `coverage = Σ_{d_i ≤ 1500} w_i / Σ w_i`（假设骑手平均 5 分钟骑行 1500m；界面写成"1.5km 覆盖订单占比"）。
- 负载比 `loadRatio = max_j(load_j) / mean_j(load_j)`，`load_j = Σ_{i∈C_j} w_i`；1.0 表示完全均衡。
- 迭代次数 `iters`、计算耗时 `ms`（用 `performance.now()`，记录纯计算时间，不含渲染）。
- 收敛代数定义为 SSE 变化 < 1e-6 相对量时的迭代数可选，不强制。

### 2.5 页面结构与交互

自上而下：

1. **顶栏**：左侧渐变 Logo（"站点"图标）+ 标题「外卖配送站点选址 · K-means 聚类实验」+ 副标题「用无监督学习回答：站点开在哪，骑手跑得最少？」；右侧徽章：`纯前端 · 零依赖`、`K-means / k-means++`、`N=240 需求点`，以及"算法说明 ↓"锚点链接。
2. **主区（双栏）**：
   - **左栏：城市地图卡片（Canvas，约 960×640，DPR 自适应）**
     - 地图背景：深色底 + 500m 网格 + 两条主干道 + 一条手绘蜿蜒河流（仅装饰，界面角落小字注明"河流为示意图，距离按直线计算"）+ 若干街区填充。
     - 需求点、簇着色光晕、站点标记（编号 S1..Sk，站点大小随负载、白色描边 + 深色填充 + 底部尖角的地图钉造型）、站点标签。
     - 迭代回放：中心点从旧位置平滑移动到新位置（可用插值），旧的分配连线淡出；"显示归属连线"开关（默认关）。
     - 鼠标悬停站点显示浮层：站点编号、订单量、服务点数、平均距离、负载占比；悬停需求点显示坐标/单量。
     - 画布左上角显示当前阶段文字（如「初始中心（k-means++）」「第 3/12 次迭代 · SSE 3.42e9」）。
   - **右栏：控制与指标**
     - 场景预设切换（工作日午高峰 / 周末晚高峰 / 随机热点）——分段按钮。
     - k 滑块（2~8，默认 5），显示 `k = 5`。
     - 初始化方式分段按钮（k-means++ / 随机初始化）。
     - 播放控制：`▶ 运行` / `⏸ 暂停` / `⏭ 单步` / `⟲ 重置`；速度滑块（慢/中/快，默认中）。
     - 开关：显示归属连线。
     - **指标卡 2×3**：SSE、平均配送距离、最大距离、1.5km 覆盖率、负载比、迭代次数/耗时。
     - **各站点负载**横向条形图（SVG），每站一行：S1、负载值、条长按占比。
   - 移动端单栏：地图在上，控制在下面板。
3. **图表区（三栏卡片）**：
   - 「收敛过程」折线图：x=迭代，y=SSE，标出首次/末次；旁注当前运行 iters。
   - 「肘部法：k 怎么选」折线图：x=k(1..8)，y=最佳 SSE（每次取 8 次重启最优，k-means++），并叠加平均配送距离（右轴或第二色线），可标记当前 k。
   - 「初始化策略对比」：点「运行 30 次对比」按钮后计算 random vs k-means++ 各 30 次（同一数据集、同一 k=5、固定种子序列），显示分组柱状图（最优/平均/最差 SSE）+ 文字结论（例如"k-means++ 平均 SSE 降低 x%，收敛到最优解比例 y/30 vs z/30"）。k 改变时结果需失效重算。
4. **算法说明区（双栏卡片）**：
   - 左：K-means 思想（3 步：选中心 → 分配 → 更新；目标函数公式；k-means++ 动机；复杂度 O(N·k·T·d)）；用 `<ol>` 写清伪代码。
   - 右：核心代码块（~25 行 JS，来自真实实现，不允许伪造），带轻量高亮（手写 span，可选）；下方注明"完整从零实现见 python/kmeans.py"。
5. **页脚**：课程信息、作者占位、仓库链接（`https://github.com/OWNER/REPO` 占位符待 Lead 替换）、"数据全部在浏览器本地生成与计算，无网络请求"。

启动时自动运行一次（k=5、k-means++、动画播放），让用户打开即见效果。重置回到初始中心状态（不自动播放）。

### 2.6 调试/测试 API（必须实现，QA 与截图要用）

挂到 `window.LAB`：
```js
LAB.version;                       // "1.0.0"
LAB.getState();                    // {preset, seed, k, init, phase, iteration, iters}
LAB.setPreset(name, seed?);        // 'workday'|'weekend'|'random'，重生成数据并重置
LAB.setSeed(seed);                 // 重新生成数据
LAB.setK(k);                       // 重算并重置
LAB.setInit('random'|'kmeans++');
LAB.run(); LAB.pause(); LAB.step(); LAB.reset(); LAB.finish(); // finish=直接跳到末态
LAB.runComparison(runs=30);        // 返回 Promise<{random:{best,mean,worst,std,hitRate},pp:{...},runs,k}>
LAB.getMetrics();                  // {sse, meanDist, maxDist, coverage, loadRatio, iters, ms}
LAB.getResult();                   // {centroids:[{x,y,load,count}], assign:[...], sse, iters, dataset:[{x,y,w}]}
LAB.getDataset();                  // [{x,y,w}]
LAB.onIdle(cb);                    // 动画空闲/结束后回调（也用于 QA 等待）
LAB.isBusy();                      // 是否在动画中
```
`finish()` 与 `runComparison()` 必须在不播放动画的情况下完成计算（截图/QA 可用）。
另外为 QA 附加纯函数导出：
```js
LAB._kmeans(points, k, init, seed);   // 返回 {centroids, assign, sse, iters, history}
LAB._metrics(dataset, centroids, assign);
```

### 2.7 配色与图表约定

- 背景 `#070d18`，卡片 `rgba(15,26,44,.72)` + 模糊，边框 `rgba(120,160,220,.14)`。
- 主色 `#22d3ee`（青）、副色 `#818cf8`（靛蓝）、琥珀 `#fbbf24`、绿 `#34d399`、红 `#fb7185`。
- 簇配色（8 色，需与深色底协调、清晰区分）：`#22d3ee, #818cf8, #fbbf24, #34d399, #fb7185, #38bdf8, #c084fc, #f97316`。
- 字体栈：`"Segoe UI","Microsoft YaHei",system-ui,-apple-system,sans-serif`；等宽：`"Cascadia Code","JetBrains Mono",Consolas,monospace`。

### 2.8 mulberry32 随机数（JS 与 Python 各自实现，供数据生成）

```js
function mulberry32(a){return function(){a|=0;a=a+0x6D2B79F5|0;var t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
```
高斯采样（Box-Muller，成对消费随机数）：
```js
const u1=Math.max(rng(),1e-12), u2=rng(); z=Math.sqrt(-2*Math.log(u1))*Math.cos(2*Math.PI*u2);
```

## 3. Python 侧规格

### 3.1 `python/kmeans.py`（核心，纯标准库，零依赖）

- 文件 docstring：用途、运行方式。类型注解 + 中文 docstring。
- 数据结构：`Point = tuple[float,float,float]` 或 `NamedTuple`（x, y, w）。
- 公开函数：
  - `kmeans_pp_init(points, k, rng) -> list[tuple[float,float]]`
  - `assign_points(points, centroids) -> list[int]`
  - `update_centroids(points, assign, k) -> list[tuple[float,float]]`（含空簇重定位）
  - `kmeans(points, k, init="kmeans++", seed=0, max_iter=100) -> Result`
  - `metrics(dataset, centroids, assign) -> dict`（键名与 JS 一致：sse/meanDist/maxDist/coverage/loadRatio/iters；Python 用 snake_case 亦可，但 results.json 必须用 JS 的 camelCase 键，方便报告统一引用）
  - `Result` dataclass：centroids, assign, sse, iters, history（history 内每步 sse/centroids/assign 可选）
- 只允许 `random`、`math` 标准库。核心函数总行数（不含 docstring/注释）≤ 80 行，体现"最小算法"。
- `python kmeans.py` 输出：预置 workday 数据集（N=240、k=5、k-means++、seed=20261208）的站点坐标（米，换算为"距左上角"）、各站订单量、SSE、平均距离、覆盖率、耗时；再输出一张 60×24 的 ASCII 地图（点用 `.`、站用 `S`），方便命令行直接演示。
- 必须包含 `if __name__ == "__main__":` 自测入口，且自测不依赖 numpy/matplotlib。

### 3.2 `python/experiment.py`（实验脚本，允许 numpy/matplotlib）

- 复用 `kmeans.py`（import），不得复制粘贴算法。
- 固定随机种子，保证可复现；运行 < 60s。
- 数据集：workday 预置（可用 numpy 生成，参数与 §2.2 相同；不要求与 JS 数据逐点相同，报告中说明两侧独立生成、语义一致即可）。
- 输出 **PNG 到 `assets/`**（figsize/字号适合 A4 文档嵌入，150dpi 左右，白底或浅色底，与深色网站截图区分；中文标签需正确显示 —— 用系统中文字体，如 `Noto Sans CJK SC` / `WenQuanYi` / `SimHei`，先 `fc-list :lang=zh` 确认，必要时指定字体文件路径；若系统无中文字体，改用英文标签并在 results.json 里说明；**不允许出现方框乱码**）。
- 图清单与内容：
  1. `fig_sites.png`：左图 需求点+热点中心（气泡大小=单量），右图 k=5 聚类结果（按簇着色、站点用星形/方块、标注 S1..S5、可加浅色连线）。两图同坐标。标注坐标轴（单位 km）。
  2. `fig_elbow.png`：k=1..8，SSE 曲线（左轴）+ 平均配送距离（右轴），标注 k=5 建议值。
  3. `fig_convergence.png`：k=5，随机初始化 vs k-means++ 的 SSE-迭代曲线（各 5 次运行画细线 + 均值粗线），说明 ++ 收敛更快更稳。
  4. `fig_init_compare.png`：k=5，各 30 次运行的 SSE 箱线图（或散点+均值线），标注 best/mean/worst。
  5. `fig_metrics.png`：双面板：站点数 k vs 1.5km 覆盖率；站点数 k vs 负载比 max/mean。标注收益递减/取舍点。
  6. `fig_concept_map.png`：用 graphviz（`dot`，已安装）绘制"知识表达系统"概念图：从 `机器学习` 分监督/无监督两支，无监督→聚类→K-means→（初始化/迭代/评价）→站点选址；节点中文，配色与报告一致；生成命令写进脚本（`dot -Tpng`），保证可复现。
- 输出 `assets/results.json`：包含所有表格数据（k=1..8 指标表、初始化对比 30 次统计、场景对比、数据规模、运行耗时等），键名清晰；同时生成 `assets/results.md`（markdown 表格，供报告直接粘贴，报告作者必须核对数字一致）。
- 输出 `assets/scenario_metrics.json`（可选）：workday vs weekend 在各自建议 k 下的指标对比。

### 3.3 `python/requirements.txt`

`numpy`, `matplotlib`（核心算法零依赖，仅实验脚本用）。

## 4. 报告规格（report-writer）

- 目标读者：课程教师；风格：中文科技实验报告，认真、有数据、有反思，**禁止空话套话与 AI 腔**（不要"在当今时代""随着…的发展"堆砌；不要每段排比）。第一人称可少量使用。
- 长度：正文 6000~9000 汉字；docx 约 12~18 页（含图）。
- 必须包含（顺序）：
  1. 封面：课程名「人工智能导论」、报告题目、作者/学号/班级/指导教师/日期（作者信息用下划线占位，由学生手填或 Lead 统一替换为「翟富凯 / 259680112」——**在 docx 中填真实姓名与学号**：翟富凯，259680112；班级/教师留空占位）。
  2. 摘要 + 关键词。
  3. 一、实验背景与目的：与课程第 5 章理论（机器学习分类、监督/无监督、聚类、K-means）的对应关系；点名"机器学习实验室 playground"（链接 https://relumeow.top/AIIntroduceCourse/ch5-ml/index.html ）中 K-means 演示的启发；明确本实验只做非神经网络方法。
  4. 二、问题分析与数学建模：业务问题→带权点集→目标函数 J；评价指标定义（SSE、平均/最大距离、覆盖率、负载比）；与 k-median/k-center 的关系；简化假设（欧氏距离、需求静态、容量不限等）。
  5. 三、算法原理：K-means 目标、Lloyd 两步迭代、单调下降证明（简述）、k-means++ 概率公式、复杂度 O(N·k·T)、k 的选择（肘部法）、缺陷与改进方向（局部最优、球形簇、K-medoids/容量约束选址 p-median）。
  6. 四、系统设计与实现：总体架构、模块划分、关键数据结构、核心代码（贴精简版 Python/JS 代码）、可视化与动画设计（历史快照回放、计算与渲染解耦）、工程优化清单（平方距离、分配稳定判定、k-means++、一次扫描、DPR、手写 SVG 图表、零依赖单文件、耗时统计）、可复现性（种子、URL 参数）。
  7. 五、实验设计与结果分析：环境；实验 1 收敛性；实验 2 肘部法选 k（结合图与表）；实验 3 初始化策略 30 次对比；实验 4 k 与覆盖率/负载的权衡；实验 5 场景迁移（工作日 vs 周末）；每组都要有"数据→现象→原因→业务解释"。
  8. 六、项目运行截图：至少 3 张（整页概览、聚类结果与指标、初始化对比面板），带图题与说明。
  9. 七、AI 辅助下的知识表达系统构建：概念图层级（机器学习→无监督→聚类→K-means→选址）、如何用 AI 生成/修订概念图与伪代码、哪些环节 AI 出错被人工纠正（写真实过程，如"AI 一开始把加权质心写成算术平均""动画与计算耦合导致卡顿"等），以及"知识表达"对理解算法的帮助。
  10. 八、总结与心得：技术、业务、方法三个层面的收获；不足与展望（K-medoids、容量约束、真实路网距离、动态需求）。
  11. 参考文献（≥6 条，含课程网站、MacQueen 1967、Arthur & Vassilvitskii 2007 k-means++、Lloyd 1982、scikit-learn 文档、MDN Canvas 等；格式统一）。
  12. 附录：核心代码片段（python/kmeans.py 核心 + JS 核心），GitHub 仓库链接。
- **必须出现的链接**：GitHub 仓库 `https://github.com/OWNER/REPO`（占位，Lead 最后替换）——在封面下方与文末各出现一次；课程网站链接。
- 图/表编号连续（图 1、表 1…），正文必须引用每张图表（"如图 3 所示"）。
- 数字必须来自 `assets/results.json` / 实测，**不允许编造**；与 Python 实验结果对照。若数字拿不到，先问 ml-python。
- 格式：A4，页边距 2.5cm/2.0cm；正文小四（12pt）宋体，行距 1.5，首行缩进 2 字符；标题黑体分级；图题居中五号；表用三线表；页眉"人工智能导论 · 机器学习实验"；页脚页码；代码用等宽字体 + 浅灰底。
- 同时输出 `report/外卖配送站点选址实验报告.md`（repo 内可读版，图用 `../assets/xx.png`）。
- `docs/knowledge-map.md`：概念图（嵌入 fig_concept_map.png）+ 三层知识结构（概念层/方法层/实现层）说明 + 关键公式速查。

## 5. 截图规格（Lead 负责，tools/screenshot.py）

技术：`chrome-headless-shell`（`.tools/`，已下载）+ Playwright（`.tools/venv`）以 `executable_path` 启动；`file://` 加载网站；通过 `window.LAB` 设置到稳定状态后截图；DPR=2，视口 1600×1100；`--force-color-profile=srgb`、`--font-render-hinting=none`。
产出：
- `assets/fig_site_overview.png`：整页全截图（暂停在末态、k=5、k-means++、显示归属连线开启）。
- `assets/fig_site_clusters.png`：仅地图卡片区域（截取 canvas + 指标栏，或用元素截图）——展示聚类结果。
- `assets/fig_site_compare.png`：初始化对比面板执行完 30 次对比后的截图。
- `screenshot.png`（README 用）：整页缩略（宽度 1600 的视口截图）。
截图脚本可复现，注释写清运行命令。

## 6. 验收标准（Definition of Done）

- [ ] `index.html` 双击打开可用，无控制台错误；默认场景自动播放完成一轮。
- [ ] 切换场景/k/初始化方式、运行/暂停/单步/重置、悬停、对比实验全部可用。
- [ ] `window.LAB` 全部 API 可用且返回结构符合 §2.6。
- [ ] Python `python/kmeans.py` 与 `python/experiment.py` 可运行，图无乱码，results.json 完整。
- [ ] JS 与 Python 在同一固定测试数据上多次迭代结果一致（QA 对拍）。
- [ ] 报告 docx 生成成功、可打开、图贴入、表格数字与 results.json 一致、含 GitHub 链接与截图。
- [ ] 截图 3 张以上，清晰、无滚动条、无错位、显示真实结果。
- [ ] README 完整（项目简介、截图、快速开始、算法、目录、实验结果、部署说明）。
- [ ] git 仓库提交干净（不包含 .tools/、__pycache__、无关大文件），GitHub Pages 可直接部署。

## 7. 协作纪律

- 任务板以 team_task_create 为准；开工前 claim 任务并核对 revision。
- 只写自己归属的文件；跨文件修改先在消息里说明。
- 每完成一个阶段用 send_message 给 lead 报：产物路径 + 自测命令 + 关键数字/截图。
- 遇到契约冲突立即问 Lead，不要自行改契约。
- 所有中文文案注意标点与术语一致性（"K-means" 统一写法、"k-means++" 小写 k、"配送站"）。
