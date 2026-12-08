# QA 验收报告 · 外卖配送站点选址（K-means 聚类）课程实践

> 审核角色：独立 QA（与实现成员分离，只读交付物、只写 `qa/`）
> 首轮审核：2026-12-08 20:10–20:25（数据基线 20:11:42 版 results.json）
> **最终复检放行：2026-12-08 20:27–20:32（P1/P2/P3 修复后，见 §1.1 修复复检记录）**
> **压缩版复检：2026-12-08 20:39–20:46（正文 10.5pt/行距 1.25/页边距 2.2×1.9cm、6 表 9 图，约 9.7 页，见 §1.2 压缩版复检记录）**
> 审核对象：`index.html`、`python/`、`assets/`、`report/`、`README.md`、仓库卫生
> 复跑脚本：`qa/test_site.py`（网站/API/交互/布局/性能）、`qa/test_parity.py`（JS↔Python 对拍 + results.json 复现）、`qa/test_report.py`（报告/docx/README/仓库）

## 0. 最终结论：**可交付**

| 维度 | 最终结果 | 说明 |
| --- | --- | --- |
| 网站功能/交互/布局/性能（`qa/test_site.py`） | **67/67 通过** | 含 P1 竞态回归用例 A3.12、`_kmeans` 非法 init 用例 A5.9b |
| JS↔Python 对拍 + 数据复现（`qa/test_parity.py`） | **20/20 通过** | 数据集逐点一致、同 seed 逐位一致、40 次重启全局最优一致、metrics 公式一致、results.json 全量可复现 |
| 报告/README/仓库（`qa/test_report.py`） | **46/46 通过** | 压缩版：表 1~6/图 1~9、正文数字、docx 结构格式、README、仓库卫生全部通过（见 §1.2） |
| 缺陷统计 | **P0=0，P1=0，P2=0，P3=1（接受风险）** | 唯一遗留 P3-5 经 Lead 决策“不修”（见下） |

**结论：所有 P0/P1/P2 已清零，P1 竞态修复已用原复现路径 + 4 组参数 + 纯 UI 路径独立复检通过；无阻塞交付项，可立即 git commit。**

> **压缩版（约 10 页）追加复检：`qa/test_report.py` 46/46 通过，未发现新缺陷；版式参数（字号/行距/页边距/表数）变化导致的测试断言之更新属测试同步，不构成交付缺陷；页数 9.7 为生成脚本的启发式估算（当前环境无 Word/LibreOffice，未做渲染级页数实测）。**

已关闭缺陷：P1-1（网站播放中切参数竞态）、P2-1（报告代码片段陈旧）、P3-1（§6.3 数字末位）、P3-3（knowledge-map RNG 表述）、P3-4（`_kmeans` 非法 init 语义）、P3-6（README 耗时描述）。
不作缺陷：P3-2（用户明确要求封面省略“班级/指导教师”，Lead 确认，属预期）。
接受风险：P3-5（docx 段落均为 Normal 样式、无 Heading 大纲级别；视觉格式符合 SPEC，导航窗格/自动目录非课程要求；Lead 决策不修）。

## 1. 缺陷列表（最终状态）

> 证据：`qa/site_results.json`、`qa/parity_results.json`、`qa/report_results.json`、`qa/docx_inspect.json`；截图在 `qa/shots/`（已被 .gitignore 忽略，可随时由脚本重拍）。

| 编号 | 级别 | 状态 | 现象与复现 | 证据 | 处置 / 建议 |
| --- | --- | --- | --- | --- | --- |
| **P1-1** | P1 | **已修复/关闭** | 播放动画中修改 k/场景/初始化/种子，旧 rAF 未取消 → `drawMap` 用新 history 按旧下标索引抛 `TypeError: can't access property "centroids", hf is undefined`，`LAB.isBusy()` 永久 true、`onIdle` 不触发、页面停在非 0 轮。复现：`?seed=20261208&noplay=1`；速度“快”；`LAB.setK(5);LAB.reset();LAB.run()`；等 `iteration>=9`；拖 k 滑块到 8。 | 修复前：`qa/shots/07_race_switch_k.png`、A3.12 FAIL（busy=True + TypeError + onIdle TIMEOUT）。修复后：A3.12 PASS（busy=False、errs=[]、iteration=0、onIdle=fired），并额外手工复检 setK/setPreset/setInit/setSeed 四种参数 + 纯 UI 滑块路径 + `finish()` 同步定格，全部 PASS。 | site-dev 已加 `cancelTransition()`（index.html:947，8 处调用）并 clamp `drawMap` 的 history 下标；复检通过。 |
| **P2-1** | P2 | **已修复/关闭** | 报告 §4.3 与附录 A.1 的 Python“核心代码”仍为旧实现（`random.Random(seed)`、`rng.sample`、旧 `update_centroids` 签名），与当前 `_Mulberry32Random`/`old_centroids` 实现及 §5.8“RNG 已对齐”矛盾。 | 修复前 C45 FAIL（md 145/149/469/471 行命中旧片段）。修复后 C45 PASS；docx 内已含 `_Mulberry32Random`，不再含 `random.Random(seed)`。 | report-writer 已替换为当前实现；复检通过。 |
| P3-1 | P3 | **已修复/关闭** | §6.3 写 `1.4289e9→1.2449e9`，而 results.json 精确值为 `1.4279e9→1.2441e9`（截图 3 位小数 1.428→1.244）。 | 修复前 C11 FAIL；修复后 C11 PASS。 | 已改为 1.4279e9→1.2441e9。 |
| P3-2 | P3 | **非缺陷（用户要求）** | 封面无“班级/指导教师”字段。 | C46：按用户要求省略，Lead 确认。 | 不修；QA 报告记录为用户明确要求。 |
| P3-3 | P3 | **已修复/关闭** | `docs/knowledge-map.md:55` 称“两套随机实现互相独立”，与已对齐 mulberry32 流矛盾；:50 依赖写 `random`。 | 修复后 knowledge-map 已改为共用 mulberry32 随机流表述（人工复核）。 | 已修。 |
| P3-4 | P3 | **已修复/关闭** | `LAB._kmeans` 非法 init 静默回退 kmeans++（Python 抛 ValueError）。 | 修复后 A5.9b PASS：`_kmeans(...,'bogus',...)` 抛错，空 init 仍回退默认 kmeans++。 | 已修。 |
| P3-5 | P3 | **接受风险（不修）** | docx 215+ 段全部 `Normal` 样式（标题用直接格式：黑体 24/16pt），无 Word Heading 大纲级别 → 导航窗格/自动目录不可用；视觉格式完全符合 SPEC。 | `qa/docx_inspect.json`（heading_formats 显示黑体/字号正确）；Lead 决策不修。 | 接受风险：导航非课程要求，打印观感与老师检查不受影响。 |
| P3-6 | P3 | **已修复/关闭** | README“单次运行约 1 ms”与 results.json `k5RunMs≈2.37ms` 量级不符。 | 修复后 README 已改为“浏览器 0.1~0.3ms、Python 约 2.4ms”。 | 已修。 |

## 1.1 修复复检记录（最终放行依据）

1. **P1 网站竞态**：`index.html` 新增 `cancelTransition()`（定义 :947；调用 :1567/1579/2083/2118/2132/2141/2164），`drawMap` 对 `fromT/toT` 做 `clamp`（:1359-1361），`LAB._kmeans` 校验 init（:2305 起）。复检结果：
   - `python3 qa/test_site.py` → **67/67 通过**，A3.12 PASS（`busy=False, errs=[], iteration=0, label='第 0 / 7 次迭代'`）。
   - 手工复检（`LAB` 路径，均从 `iteration≥9` 的播放中触发）：`setK(2)` / `setPreset('weekend')` / `setInit('random')` / `setSeed(12345)` 四组 → 立即 `isBusy()==false`、无控制台错误、`onIdle` 均 `fired`、结束后 `iteration==0`。
   - 纯 UI 路径（快速度播放中拖动 k 滑块）→ 无错误、`busy=false`、`iteration=0`。
   - `finish()` 仍同步：调用返回时 `iteration==iters`、`isBusy()==false`、`getMetrics()` 非空（dt≈5ms）。
2. **报告/docx**：§4.3/附录 A.1 代码已含 `_Mulberry32Random`，§6.3 数字已改为 1.4279/1.2441；docx 由最终 md 重新生成，页眉页脚/超链接/格式复检通过；docx 内嵌 9 张图片与 `assets/` 9 张图 md5 完全一致。（此处为压缩前版本记录；用户 20:4x 又要求压缩到约 10 页，压缩版复检见 §1.2。）
3. **README / knowledge-map / `_kmeans`**：对应 P3 项复检通过。
4. **截图资产保持不动**：按 Lead 要求，`assets/fig_site_*.png` 与 `screenshot.png` 保持为报告 docx 内嵌的同一版本，QA 本轮未重拍、未覆盖（视觉未因竞态修复改变）。
5. 最终三套脚本复跑：`test_site.py 67/67`、`test_parity.py 20/20`、`test_report.py 46/46`，结果已写入 `qa/*_results.json`。

## 1.2 压缩版（约 10 页）复检记录

**触发**：用户要求把报告由约 17.7 页压缩到约 10 页；report-writer 重排后（正文五号 10.5pt、行距 1.25、页边距上下 2.2cm/左右 1.9cm、图缩小、表 9→6、正文汉字约 6257），仅对报告一致性做回归，未重跑网站/对拍。

**结论：压缩版通过（46/46），未发现新缺陷；用户硬性要求全部保留。**

| 检查点 | 结果 | 证据 |
| --- | --- | --- |
| 结构完整（封面/摘要/关键词/一~八章/参考文献/附录） | 通过 | C1；第七章标题压缩为“AI 辅助下的知识表达系统”（原“构建”），内容保留 |
| 图 1~9 连续且正文逐一引用 | 通过 | C14；9 张图路径均存在（C13） |
| 表 1~6 连续且正文逐一引用（原 9 表压到 6 表） | 通过 | C15/C0；表 1 评价指标、表 2 站点明细、表 3 收敛、表 4 肘部、表 5 初始化、表 6 场景 |
| 表 2/3/4/5/6 数字与 results.json 一致 | 通过 | C3~C7（表 3 压缩删去“末态最优”列、表 5 删去“中位数”列，其余数字全对） |
| §5.1 数据集数字与 results.json 一致（N/4845/6~50/20.19） | 通过 | C2（压缩版删去“平均坐标”行，SPEC 未强制，接受） |
| 重点数字：k=5 主结果 1.2005e9/438.4/1155.8/1.489/8；单次 1.2018e9/438.5/1138.8/1.45/11/2.35ms/差 0.112% | 通过 | C9 正文 30 项数字核对 + C11 §6 口径 |
| 初始化 ±0.5%：12.9%/35.3%/68.2%/24/30 vs 28/30/7.9 vs 8.0 | 通过 | C6/C9 |
| 周末 1.849e9/543.8/1563.3/99.69%/1.228/6；k=5→6 边际 12.8%；k=6 1.047、k=8 0.864 | 通过 | C7/C9 |
| 硬性要求：GitHub 链接（2 次）、3 张运行截图（图 6/7/8）、第八章“总结与心得” | 通过 | C18；C13；C1+人工阅读确认第八章技术/业务/方法/不足/心得五段完整 |
| docx：141 段/6 表/9 图；A4；页边距 2.2×1.9cm；正文宋体 10.5pt/行距 1.25/首行缩进 21pt；标题黑体 24/16pt；页眉页脚 PAGE/NUMPAGES；无乱码/占位；9 图 md5 与 assets 一致 | 通过 | C21/C22/C23/C25/C26/C27/C28；`make_report_docx.py --check`：表格 6、内嵌图片 9、汉字 6257、占位 0、图题 9/表题 6 连续、**估算约 9.7 页** |
| README/仓库不受压缩影响 | 通过 | C30~C43（README 未改动；`*.zip` 提交包已按 .gitignore 排除，不算超大文件） |

**测试同步说明（非缺陷）**：压缩改变了版式与表结构，`qa/test_report.py` 中 7 处断言已按新版同步更新——C0/C15/C25（表 1~6）、C21（段落 >100、表 6）、C22（页边距 2.2/1.9）、C28（正文 10.5pt/1.25/缩进 21pt）、C2/表 3/表 5 列裁剪、C29（自检“表格 6/9.7 页”）；C11 改为检查 §6 截图口径数字（1.2018e9 vs 1.2005e9、12.9%、24/30、28/30）。更新后 46/46 全通过。

**页数说明**：9.7 页为 `report/make_report_docx.py --check` 的启发式估算（按字符/行/图高估算）；当前环境无 Word/LibreOffice，无法渲染实测页数。若老师要求严格 10 页内，建议用 Word/WPS 打开确认一次（本报告未发现超页风险，压缩后正文 6227 汉字 + 9 图 6 表）。

**复现**：

```bash
python3 qa/test_report.py                    # 46/46（本压缩版）
.tools/venv/bin/python report/make_report_docx.py --check   # 输出“估算页数约 9.7 页”
```

## 2. 已通过的关键验收项（最终证据）

### A. 网站（`qa/test_site.py`，67/67）

- **A1 单文件/零外部依赖**：`file://` 直接打开，资源请求为空；无外链 script/link/img/iframe；仅 2 个 GitHub 链接（页眉/页脚）；默认自动播放一轮后 `phase=done`、`iteration=iters=11`；无控制台错误。
- **A2 `window.LAB` 全部 API**：`version/getState/setPreset/setSeed/setK/setInit/run/pause/step/reset/finish/runComparison/getMetrics/getResult/getDataset/onIdle/isBusy/_kmeans/_metrics` 全部可用且返回结构符合 SPEC §2.6；`finish()` 同步定格末态；`run()` 后立即 `finish()` 无竞态；`setK(2..8)` 正确重算，非法 k/preset/init 抛错；`runComparison(30)` 结构与 DOM 面板文字一致（平均改善 12.9%、±0.5% 命中 24/30 vs 28/30）。
- **A3 交互**：三场景、k=2..8、两种初始化、运行/暂停/单步/重置、速度滑块（慢 5.87s vs 快 1.62s）、归属连线、站点/需求点悬停浮层、seed+1 重新生成、按钮 disabled 态全部正常；**新增 A3.12（播放中切参数）PASS**。无头 Firefox `hasFocus()==False`，真实键盘 Enter/Space 激活无法自动验证，已核验主按钮为可聚焦原生 `<button>`、分段按钮有 `aria-pressed`、滑块有 `aria-label`（建议桌面浏览器人工抽查一次，不影响放行）。
- **A4 布局**：1600×1100 / 1440×900 / 1000 / 768 / 390 五档均无横向溢出、无元素越界、双栏/单栏无重叠；390 宽下控制按钮/滑块全部可见可点。
- **A5 指标与算法不变量**：`getMetrics` 与 QA 独立重算逐项一致（<1e-12）；`_metrics` 一致；history SSE 严格不增；末态分配=最近中心；真实数据 k=2/5/8×两种初始化均为 k 个非空簇；k=1、k=N=240、重复点、1e9 极远坐标不崩溃；非法 k/空输入/非法 init 抛错。
- **A6 性能**：导航→LAB 就绪 43 ms（<500ms）；k=8 单次纯计算 0.25 ms（<20ms）；`finish(k=8)` 5 ms；`runComparison(30)` 7~11 ms；无控制台错误。

### B. JS↔Python 对拍 + 数据复现（`qa/test_parity.py`，20/20）

- 三预设数据集逐点一致：权重 0 处不符，坐标最大差 4.55e-13 m（<1e-9）。
- 同 seed 0..9 × 两种初始化共 20 组：迭代次数、`assign`、中心一致，SSE 相对差 0。
- 40 次 k-means++ 重启全局最优 SSE 一致（相对差 0）。
- JS/Python `metrics()` 在普通/空簇/极端 3 组输入上逐项一致（含 1.5km 覆盖率、负载比）。
- `assets/results.json` 全量可复现：datasetStats、k=5 单次（1.2018e9/11 次）、k=5 8 次重启最优（1.2005e9/8 次）、肘部法 k=1..8、30×2 初始化对比（±0.5% 命中 24/30 vs 28/30）、weekend k=4；6 张 PNG 与仓库文件逐字节相同；`python3 python/parity_check.py` 通过。

### C. 报告 / docx / README / 仓库（`qa/test_report.py`，46/46）

- **结构**：封面 + 摘要/关键词 + 一~八章 + 参考文献（9 条）+ 附录；摘要+一~八章汉字 8959（SPEC 6000~9000）。
- **数字**：压缩版表 1~6 全部与 `results.json` 一致（表 2 站点明细、表 3 收敛、表 4 肘部法、表 5 初始化对比、表 6 场景迁移）；第 5 章正文 30 个关键数字核对通过；无旧版数字残留（1.1976/13.0%/15.2%/35.4%/68.6%/3/30/7/30 等均无）。
- **图/表**：图 1~9、表 1~9 编号连续且正文逐一引用；9 张图片路径存在；GitHub 链接正确（封面+附录 2 次）、课程网站链接正确；无 OWNER/REPO/TBD/占位；§4.3/A.1 代码为当前实现（`_Mulberry32Random`）、§6.3 数字正确。
- **docx（压缩版）**：python-docx 可打开；段落 141、表格 6、内嵌 PNG 9；A4/上下 2.2cm/左右 1.9cm；页眉“人工智能导论 · 机器学习实验”，页脚含 `PAGE`/`NUMPAGES` 域（缓存 1/1，Word/WPS 打开自动更新）；标题黑体 24/16pt、正文宋体五号 10.5pt/行距 1.25/首行缩进 21pt；估算约 9.7 页、6257 汉字、无乱码、无占位；超链接指向真实仓库；9 图 md5 与 `assets/` 一致。
- **README**：相对链接全部存在；`screenshot.png` 为 PNG；数字为最终值（1.2005/1.047/0.864/12.9%/35.3%/68.2%/28/30/24/30/4,845/438.4/1.489/1.313/1.404）；章节完整。
- **仓库卫生**：SPEC 交付文件齐全；assets 9 图 + results；无临时文件/超大无关文件；`.gitignore` 覆盖 `.tools/`、`__pycache__/`、`report/build/`、`qa/_repro/`、`qa/shots/`；`index.html` 无外部资源；LICENSE MIT；`python/kmeans.py` 核心 72 行（≤80）。

## 3. 复现命令

```bash
cd "/run/media/fukai/Data/Desktop/AIWorkArea/人工智能导论/12.8"

# 网站 QA（系统 python3 + 已装 Firefox；脚本经 tools/bidi.py 启无头 Firefox）
python3 qa/test_site.py            # 约 31s，输出 qa/site_results.json + qa/shots/
python3 qa/test_parity.py          # 约 1s，输出 qa/parity_results.json
python3 qa/test_report.py          # 约 5s，输出 qa/report_results.json

# 报告 docx 结构（需 .tools/venv 的 python-docx；test_report.py 会自动调用）
.tools/venv/bin/python qa/docx_inspect.py > qa/docx_inspect.json
.tools/venv/bin/python report/make_report_docx.py --check   # 系统 python3 缺 python-docx

# 交付物自带复现命令
python3 python/kmeans.py
python3 python/parity_check.py
MPLCONFIGDIR=.tools/mplcache python3 python/experiment.py   # 会重写 assets/，非 QA 默认执行
```

P1 竞态的最小复现（已修复；保留作为回归用例，A3.12 自动覆盖）：

```python
import sys, pathlib, time
sys.path.insert(0, 'tools')
from bidi import BidiSession
url = pathlib.Path('index.html').resolve().as_uri() + '?seed=20261208&noplay=1'
with BidiSession(1600, 1100) as s:
    s._cmd('script.addPreloadScript', {'functionDeclaration':
        "() => { window.__E__=[]; addEventListener('error', e => __E__.push(e.message)); }"})
    s.navigate(url); s.wait_js('window.LAB')
    s.js("(()=>{const e=document.getElementById('speedSlider');e.value='2';"
         "e.dispatchEvent(new Event('input',{bubbles:true}));LAB.setK(5);LAB.reset();})()")
    s.js("LAB.run()")
    s.wait_js("LAB.getState().iteration >= 9", timeout=25)
    s.js("LAB.setK(8)")          # 播放中切参数（修复前此处抛 TypeError 且 isBusy 卡死）
    time.sleep(1)
    print(s.js('JSON.stringify({busy:LAB.isBusy(), errs:__E__, st:LAB.getState()})'))
    # 修复后期望：busy=false, errs=[], iteration=0
```

## 4. 审核方法与独立性说明

- 全部检查由独立脚本实现：指标公式、算法不变量、数据集一致性均用 QA 侧重写代码重算，不复用被测 `metrics()` 自证；对拍从 `index.html` 抽取纯计算核心后由 Node 执行，不修改网站。
- 未修改任何交付物（`index.html`/`python/`/`assets/`/`report/`/`README.md`）；仅写 `qa/`。`make_report_docx.py --check` 会按脚本设计由最终 md 重新生成 docx（内容与 20:25 定稿一致，已核对 9 图 md5 与 assets 相同）。
- 数据中间态（20:11 前旧 results.json 与旧 kmeans.py 不匹配）已在定稿后独立复算确认 0 差异；本报告全部结论基于 20:11:42 数据基线 + 20:25 报告定稿 + P1 修复后代码。
- 无头环境限制：Firefox `document.hasFocus()` 恒 False，键盘 Enter/Space 的真实激活无法自动验证（已做结构检查）；其余结论均由脚本可稳定复现。
