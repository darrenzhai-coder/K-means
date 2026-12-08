#!/usr/bin/env python3
"""报告 / README / 仓库卫生 的独立 QA 检查（qa-reviewer）。

只读交付物、只写 qa/。docx 检查通过 .tools/venv/bin/python qa/docx_inspect.py 完成
（系统 python3 没有 python-docx）；若 venv 不存在，docx 项标记 SKIP 并在报告说明。

运行：
    python3 qa/test_report.py
退出码：0=通过；1=有失败项。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MD = ROOT / "report" / "外卖配送站点选址实验报告.md"
DOCX = ROOT / "report" / "外卖配送站点选址实验报告.docx"
RESULTS = json.loads((ROOT / "assets" / "results.json").read_text(encoding="utf-8"))
README = ROOT / "README.md"
VENV_PY = ROOT / ".tools" / "venv" / "bin" / "python"
STEM = "外卖配送站点选址实验报告"

RESULTS_Q: list[dict] = []


def record(cid: str, ok: bool | None, detail: str = "") -> None:
    RESULTS_Q.append({"id": cid, "ok": ok, "detail": detail})
    tag = "PASS" if ok is True else ("FAIL" if ok is False else "SKIP")
    print(f"[{tag}] {cid}: {detail}", flush=True)


def rel(a: float, b: float) -> float:
    return abs(a - b) / max(1e-12, abs(a), abs(b))


def nearly(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------
def parse_tables(md: str) -> dict[int, list[list[str]]]:
    """返回 {表号: [[表头], [数据行], ...]}，表号取自表格前的 **表 N ...**。"""
    lines = md.splitlines()
    tables: dict[int, list[list[str]]] = {}
    cur_title = None
    i = 0
    while i < len(lines):
        m = re.match(r"^\*\*表\s*(\d+)\s*([^*]*)\*\*", lines[i])
        if m:
            cur_title = int(m.group(1))
        if lines[i].strip().startswith("|") and i + 1 < len(lines) \
                and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            rows: list[list[str]] = []
            header = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            rows.append(header)
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            if cur_title is not None:
                tables[cur_title] = rows
            i = j
            continue
        i += 1
    return tables


def clean(cell: str) -> str:
    return re.sub(r"\*\*", "", cell).replace(" ", "").strip()


def num(cell: str) -> float:
    c = clean(cell).replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", c)
    if not m:
        raise ValueError(f"无法解析数字: {cell!r}")
    return float(m.group())


def pct(cell: str) -> float:
    return num(cell)


def check_table3(t: dict) -> None:
    rows = t.get(3)
    ds = RESULTS["datasetStats"]
    kv = {clean(r[0]): r[1] for r in rows[1:]}
    ws = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", kv["单量范围/均值"])]
    coords = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", kv["需求点平均坐标"])]
    checks = {
        "N": clean(kv["需求点数N"]) == str(ds["n"]),
        "总订单量": num(kv["总订单量"]) == ds["totalWeight"],
        "单量范围/均值": ws[0] == ds["minWeight"] and ws[1] == ds["maxWeight"]
                       and nearly(ws[2], ds["meanWeight"], 0.005),
        "平均坐标": nearly(coords[0], ds["meanX"], 0.5)
                    and nearly(coords[1], ds["meanY"], 0.5),
        "重复坐标数": num(kv["重复坐标数"]) == ds["duplicateCoords"],
        "热点数": num(kv["热点数"]) == len(ds["hotspots"]),
    }
    record("C2. 表3 数据集统计与 results.json 一致", all(checks.values()),
           f"失败项={[k for k, v in checks.items() if not v]}")


def check_table4(t: dict) -> None:
    rows = t.get(4)[1:]
    st = RESULTS["kmeansK5"]["stations"]
    bad = []
    if len(rows) != len(st):
        bad.append(f"行数 {len(rows)} != {len(st)}")
    for row, exp in zip(rows, st):
        vals = {"x": num(row[1]), "y": num(row[2]), "load": num(row[3]),
                "count": num(row[4]), "meanDist": num(row[5]),
                "share": pct(row[6])}
        if (not nearly(vals["x"], exp["x"], 1) or not nearly(vals["y"], exp["y"], 1)
                or vals["load"] != exp["load"] or vals["count"] != exp["count"]
                or not nearly(vals["meanDist"], exp["meanDist"], 0.1)
                or not nearly(vals["share"], exp["share"] * 100, 0.1)):
            bad.append(f"S{exp['id']}: {vals} vs {exp}")
    record("C3. 表4 站点明细与 results.json 一致", not bad, f"不一致={bad}")


def check_table5(t: dict) -> None:
    rows = t.get(5)[1:]
    exp = {"随机初始化": RESULTS["convergence"]["randomSummary"],
           "k-means++": RESULTS["convergence"]["kmeans++Summary"]}
    bad = []
    for row in rows:
        name = clean(row[0])
        s = exp[name]
        lo, hi = [int(x) for x in clean(row[2]).split("~")]
        ok = (nearly(num(row[1]), s["meanIters"], 0.05) and lo == s["minIters"]
              and hi == s["maxIters"]
              and nearly(num(row[3]), s["meanFinalSse"] / 1e9, 0.001)
              and nearly(num(row[4]), s["bestFinalSse"] / 1e9, 0.001))
        if not ok:
            bad.append(name)
    record("C4. 表5 收敛性摘要与 results.json 一致", not bad, f"不一致={bad}")


def check_table6(t: dict) -> None:
    rows = t.get(6)[1:]
    exp = {r["k"]: r for r in RESULTS["elbow"]["rows"]}
    bad = []
    for row in rows:
        k = int(num(row[0]))
        e = exp[k]
        ok = (nearly(num(row[1]), e["sse"] / 1e9, 0.001)
              and nearly(num(row[2]), e["meanDist"], 0.1)
              and nearly(num(row[3]), e["maxDist"], 0.1)
              and nearly(pct(row[4]), e["coverage"] * 100, 0.01)
              and nearly(num(row[5]), e["loadRatio"], 0.001)
              and int(num(row[6])) == e["iters"])
        if not ok:
            bad.append(k)
    record("C5. 表6 肘部法 8 行与 results.json 一致", not bad, f"不一致的 k={bad}")


def check_table7(t: dict) -> None:
    rows = t.get(7)[1:]
    exp = {"随机初始化": RESULTS["initCompare"]["random"],
           "k-means++": RESULTS["initCompare"]["kmeans++"]}
    bad = []
    for row in rows:
        name = clean(row[0])
        e = exp[name]
        ok = (nearly(num(row[1]), e["best"] / 1e9, 0.001)
              and nearly(num(row[2]), e["mean"] / 1e9, 0.001)
              and nearly(num(row[3]), e["worst"] / 1e9, 0.001)
              and nearly(num(row[4]), e["std"] / 1e9, 0.001)
              and nearly(num(row[5]), e["median"] / 1e9, 0.001)
              and clean(row[6]) == f"{e['hitCount']}/30"
              and nearly(num(row[7]), e["meanIters"], 0.05))
        if not ok:
            bad.append(name)
    record("C6. 表7 初始化对比与 results.json 一致（含 ±0.5% 命中 24/28）",
           not bad, f"不一致={bad}")


def check_table8(t: dict) -> None:
    rows = t.get(8)[1:]
    exp = {"工作日午高峰": RESULTS["scenarioCompare"]["workday"],
           "周末晚高峰": RESULTS["scenarioCompare"]["weekend"]}
    bad = []
    for row in rows:
        name = clean(row[0])
        e = exp[name]
        m = e["metrics"]
        ok = (int(num(row[1])) == e["recommendedK"]
              and nearly(num(row[2]), m["sse"] / 1e9, 0.001)
              and nearly(num(row[3]), m["meanDist"], 0.1)
              and nearly(num(row[4]), m["maxDist"], 0.1)
              and nearly(pct(row[5]), m["coverage"] * 100, 0.01)
              and nearly(num(row[6]), m["loadRatio"], 0.001)
              and int(num(row[7])) == m["iters"])
        if not ok:
            bad.append(name)
    record("C7. 表8 场景迁移与 results.json 一致", not bad, f"不一致={bad}")


def check_table9(t: dict) -> None:
    """表 9 是刻意的两列对照：网站单次运行 vs Python 8 次重启最优。
    允许报告按显示精度四舍五入（SSE 4 位、距离整数/1 位、负载比 3 位）。"""
    d = RESULTS["kmeansK5"]["defaultSingleRun"]["metrics"]
    c = RESULTS["kmeansK5"]["metrics"]
    rows = t.get(9)[1:]
    kv = {clean(r[0]): (r[1], r[2]) for r in rows}
    bad = []

    def pair(key, site, canon, tol_site, tol_canon):
        s, cc = kv[key]
        if not nearly(num(s), site, tol_site) or not nearly(num(cc), canon, tol_canon):
            bad.append((key, s, cc, site, canon))

    pair("加权SSE/1e9单量·m²", d["sse"] / 1e9, c["sse"] / 1e9, 5e-5, 5e-5)
    pair("平均配送距离/m", d["meanDist"], c["meanDist"], 0.5, 0.05)
    pair("最大配送距离/m", d["maxDist"], c["maxDist"], 0.5, 0.05)
    pair("1.5km覆盖率", d["coverage"] * 100, c["coverage"] * 100, 0.05, 0.005)
    pair("负载比", d["loadRatio"], c["loadRatio"], 0.005, 0.0005)
    pair("迭代次数", d["iters"], c["iters"], 0.001, 0.001)
    record("C8. 表9 单次运行 vs 8 次重启最优两列分别与 results.json 一致（允许显示精度）",
           not bad, f"不一致={bad}")


def check_inline_numbers(md: str) -> None:
    el = {r["k"]: r for r in RESULTS["elbow"]["rows"]}
    ic = RESULTS["initCompare"]
    conv = RESULTS["convergence"]
    sc = RESULTS["scenarioCompare"]
    k5 = RESULTS["kmeansK5"]
    checks = []

    def has(tok: str, why: str) -> None:
        checks.append((tok, tok in md, why))

    def formula(expr: str, expect: str, why: str) -> None:
        checks.append((f"{expr}->{expect}", expect in md, why))

    # §5.2
    has("1.2005", "k=5 主结果 SSE")
    has("438.4", "平均距离")
    has("1155.8", "最大距离")
    has("1.489", "负载比")
    has("8 次迭代", "主结果迭代次数")
    has("1.2018", "命令行单次 SSE")
    has("1138.8", "单次最大距离")
    has("11 次迭代", "单次迭代次数")
    # 0.112% 误差
    computed = abs(k5["defaultSingleRun"]["metrics"]["sse"] - k5["metrics"]["sse"]) / k5["metrics"]["sse"] * 100
    has(f"{computed:.3f}%", "单次与最优差异百分比")
    # §5.3
    has("5.8", "随机平均迭代")
    has("7.0", "++ 平均迭代")
    has("1.329", "随机末态均值")
    has("1.201", "++ 末态均值")
    # §5.4
    has("12.133", "k=1 SSE")
    has("48.01%", "k=1 覆盖率")
    has("5.206", "k=2 SSE")
    has("93.70%", "k=2 覆盖率")
    has("57.1%", "k=2 相对降幅")
    has("1.910", "k=4 SSE")
    has("37.2%", "k=5 相对降幅")
    imp56 = (el[5]["sse"] - el[6]["sse"]) / el[5]["sse"] * 100
    has(f"{imp56:.1f}%", "k=5→6 边际收益")
    # §5.5
    has("24/30", "随机 ±0.5% 命中")
    has("28/30", "++ ±0.5% 命中")
    has("12.9%", "平均改善")
    has("35.3%", "最差解改善")
    has("68.2%", "标准差缩小")
    # §5.7
    has(f"{sc['delta']['ssePct']:.1f}%", "周末 SSE 变化")
    has(f"{sc['delta']['meanDistPct']:.1f}%", "周末平均距离变化")
    has("99.69%", "周末覆盖率")
    has("1563.3", "周末最大距离")
    failed = [(t, why) for t, cond, why in checks if not cond]
    record("C9. 第 5 章正文关键数字与 results.json 一致", not failed,
           f"缺失/不一致={failed[:8]}（共 {len(checks)} 项）")

    # 旧口径/旧数字残留扫描
    stale = ["1.1976", "1.197642", "13.0%", "15.2%", "35.4%", "68.6%",
             "3/30", "7/30", "6.8%", "8.0 vs 6.8", "1e-9 以内视为命中"]
    hits = [(s, md.find(s)) for s in stale if s in md]
    record("C10. 无旧版数字/口径残留（1.1976 / 13.0% / 3/30 / 7/30 等）",
           not hits, f"残留={hits}")

    # §6.3 对比面板文字数字：图 8 截图 3 位小数显示 1.428e9→1.244e9；
    # results.json 精确值 4 位小数是 1.4279e9→1.2441e9（报告写成 1.4289/1.2449 属末位笔误）
    seg = md[md.find("### 6.3"): md.find("## 七、")]
    im = RESULTS["initCompare"]
    exact = (round(im["random"]["mean"] / 1e9, 4), round(im["kmeans++"]["mean"] / 1e9, 4))
    ui3 = (round(im["random"]["mean"] / 1e9, 3), round(im["kmeans++"]["mean"] / 1e9, 3))
    wrong = "1.4289e9" in seg or "1.2449e9" in seg
    record("C11. §6.3 对比面板引用数字与截图/结果一致（末位精度）",
           not wrong,
           f"JSON 精确 4 位={exact}，界面 3 位={ui3}；报告写 1.4289e9→1.2449e9={wrong}"
           + ("（末位笔误，应为 1.4279e9→1.2441e9，P3）" if wrong else ""))
    # §6.2 网站单次运行站点负载（与 python 同 seed 单次运行一致）
    try:
        sys.path.insert(0, str(ROOT / "python"))
        import kmeans as km
        pts = km.generate_dataset("workday", km.N_POINTS, km.DEFAULT_SEED)
        r = km.kmeans(pts, 5, init="kmeans++", seed=km.DEFAULT_SEED)
        stats = km.cluster_stats(pts, r.centroids, r.assign)
        loads = [s["load"] for s in stats]
        md_flat = md.replace(",", "").replace("，", "")
        load_ok = all(str(int(load)) in md_flat for load in loads) \
            and "合计" in md_flat and "4845" in md_flat
        record("C12. §6.2 网站单次运行 5 站负载与 Python 同 seed 运行一致", load_ok,
               f"Python 单次 loads={[int(x) for x in loads]}，报告出现="
               f"{[int(x) for x in loads if f'{int(x):,}' in md]}")
    except Exception as exc:  # noqa: BLE001
        record("C12. §6.2 网站单次运行 5 站负载与 Python 同 seed 运行一致", False,
               f"{type(exc).__name__}: {exc}")


def check_figures_tables(md: str) -> None:
    imgs = re.findall(r"!\[([^\]]*)\]\(([^)]+)\)", md)
    paths = [p for _, p in imgs]
    missing = [p for p in paths if not (MD.parent / p).resolve().exists()]
    record("C13. 报告 9 张图片引用路径均存在", len(imgs) == 9 and not missing,
           f"图片 {len(imgs)} 张，缺失={missing}")

    # 图题：图片后紧跟的 *图 N ...* 行
    fig_caps = re.findall(r"^\*图\s*(\d+)\s", md, re.M)
    tab_caps = re.findall(r"^\*\*表\s*(\d+)\s", md, re.M)
    fig_nums = [int(x) for x in fig_caps]
    tab_nums = [int(x) for x in tab_caps]
    # 正文引用：去掉图题行后，正文出现「图 N」「表 N」
    body = re.sub(r"^\*图\s*\d+.*$", "", md, flags=re.M)
    body = re.sub(r"^\*\*表\s*\d+.*$", "", body, flags=re.M)
    ref_fig = sorted({int(x) for x in re.findall(r"图\s*(\d+)", body)})
    ref_tab = sorted({int(x) for x in re.findall(r"表\s*(\d+)", body)})
    record("C14. 图编号 1~9 连续且有正文引用",
           fig_nums == list(range(1, 10)) and ref_fig == list(range(1, 10)),
           f"图题={fig_nums} 正文引用={ref_fig}")
    record("C15. 表编号 1~9 连续且有正文引用",
           tab_nums == list(range(1, 10)) and ref_tab == list(range(1, 10)),
           f"表题={tab_nums} 正文引用={ref_tab}")


def check_structure(md: str) -> None:
    need = ["# 外卖配送站点选址实验报告", "摘要", "关键词",
            "## 一、实验背景与目的", "## 二、问题分析与数学建模", "## 三、算法原理",
            "## 四、系统设计与实现", "## 五、实验设计与结果分析", "## 六、项目运行截图",
            "## 七、AI 辅助下的知识表达系统构建", "## 八、总结与心得",
            "## 参考文献", "## 附录"]
    missing = [x for x in need if x not in md]
    record("C1. 报告结构完整（封面/摘要/一~八/参考文献/附录）", not missing,
           f"缺失={missing}")
    # 字数：SPEC「正文」按 摘要 + 第一~八章 统计（不含封面、参考文献、附录、代码块）
    i_abs = md.find("## 摘要")
    i_ref = md.find("## 参考文献")
    body = re.sub(r"```.*?```", "", md[i_abs:i_ref] if i_abs >= 0 and i_ref > i_abs else md,
                  flags=re.S)
    cjk_body = len(re.findall(r"[\u4e00-\u9fff]", body))
    cjk_total = len(re.findall(r"[\u4e00-\u9fff]",
                               re.sub(r"```.*?```", "", md, flags=re.S)))
    record("C16. 正文汉字数在 SPEC 区间（6000~9000）", 6000 <= cjk_body <= 9000,
           f"摘要+一~八章={cjk_body}（全文含封面/参考/附录={cjk_total}）")
    # 参考文献 ≥6（格式 [1] [2] …）
    refs = md[md.find("## 参考文献"):md.find("## 附录")]
    n_refs = len(re.findall(r"^\[\d+\]", refs, re.M))
    record("C17. 参考文献 ≥6 条", n_refs >= 6, f"条目数={n_refs}")
    # 链接
    gh = "https://github.com/darrenzhai-coder/K-means"
    course = "https://relumeow.top/AIIntroduceCourse/ch5-ml/index.html"
    record("C18. GitHub 仓库链接出现 2 次且无 OWNER/REPO 占位",
           md.count(gh) == 2 and "OWNER" not in md and "REPO" not in md,
           f"GitHub 链接 {md.count(gh)} 次，OWNER={'OWNER' in md}")
    record("C19. 课程网站链接存在", course in md, f"出现 {md.count(course)} 次")
    bad = [w for w in ("TBD", "TODO", "FIXME", "占位", "待填", "待补", "XXX") if w in md]
    record("C20. 无 TBD/占位/待填标记", not bad, f"命中={bad}")


# ---------------------------------------------------------------------------
# docx
# ---------------------------------------------------------------------------
def check_docx() -> None:
    if not DOCX.exists():
        record("C21. docx 存在", False, str(DOCX))
        return
    if not VENV_PY.exists():
        record("C21. docx 结构/内容检查", None, f"缺少 {VENV_PY}，无法用 python-docx 检查")
        return
    proc = subprocess.run([str(VENV_PY), str(ROOT / "qa" / "docx_inspect.py")],
                          capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        record("C21. docx 可打开并结构化检查", False, proc.stderr[-500:])
        return
    d = json.loads(proc.stdout)
    record("C21. docx 可打开：段落/表格/内嵌图片数量", d["tables"] == 9
           and d["inline_shapes"] == 9 and len(d["media"]) == 9 and d["paragraphs"] > 150,
           f"段落={d['paragraphs']} 表格={d['tables']} 图片={d['inline_shapes']}")
    page = d["page"]
    record("C22. docx 版式：A4、页边距 2.5/2.0cm、页眉、页脚页码域",
           page["w_cm"] == 21.0 and page["h_cm"] == 29.7
           and page["mt_cm"] == 2.5 and page["mb_cm"] == 2.5
           and page["ml_cm"] == 2.0 and page["mr_cm"] == 2.0
           and d["headers"] == ["人工智能导论 · 机器学习实验"]
           and "PAGE" in d["footer_fields"] and "NUMPAGES" in d["footer_fields"],
           f"page={page} header={d['headers']} footer_fields={d['footer_fields']}")
    record("C23. docx 图片为 9 张独立 PNG 且非占位",
           len(d["media"]) == 9 and all(m["bytes"] > 30000 for m in d["media"])
           and not d["placeholders"],
           f"图片字节={[m['bytes'] for m in d['media']]}")
    record("C24. docx 超链接指向真实仓库、无 OWNER/REPO 占位",
           d["hyperlinks"] == ["https://github.com/darrenzhai-coder/K-means"]
           and not d["placeholders"],
           f"links={d['hyperlinks']} placeholders={d['placeholders']}")
    record("C25. docx 图题/表题编号 1~9 连续",
           d["fig_numbers"] == list(range(1, 10)) and d["tab_numbers"] == list(range(1, 10)),
           f"图={d['fig_numbers']} 表={d['tab_numbers']}")
    missing_num = [k for k, v in d["key_numbers"].items() if not v and k != "+0.5%"]
    record("C26. docx 含最终关键数字、无旧数字残留、无乱码",
           not missing_num and not d["stale_hits"] and not d["has_garbled_boxes"],
           f"缺数字={missing_num} 旧数字={[h['token'] for h in d['stale_hits']]} "
           f"乱码={d['has_garbled_boxes']}")
    record("C27. docx 汉字数 6000~9000",
           6000 <= d["cjk_chars"] <= 9000, f"{d['cjk_chars']}")
    hf = {h["text"]: h for h in d["heading_formats"]}
    body = d["body_formats"]
    ok_fmt = (hf.get("外卖配送站点选址实验报告", {}).get("size_pt") == 24.0
              and all(h.get("font") == "黑体" and h.get("size_pt") == 16.0
                      for k, h in hf.items() if k != "外卖配送站点选址实验报告")
              and body and all(b.get("font") == "宋体" and b.get("size_pt") == 12.0
                               and b.get("line_spacing") == 1.5
                               and b.get("first_indent_pt") == 24.0 for b in body))
    record("C28. docx 标题黑体分级/正文宋体小四/1.5 倍行距/首行缩进 2 字符", ok_fmt,
           f"标题={[(h['text'], h['size_pt'], h['font']) for h in d['heading_formats']]} "
           f"正文={body[:1]}")

    # 生成脚本自检
    proc2 = subprocess.run([str(VENV_PY), str(ROOT / "report" / "make_report_docx.py"),
                            "--check"], capture_output=True, text=True, timeout=300)
    out = proc2.stdout + proc2.stderr
    ok = (proc2.returncode == 0 and "表格 9" in out and "内嵌图片 9" in out
          and "占位 0 处" in out and "编号连续" in out)
    record("C29. make_report_docx.py --check 自检通过", ok,
           " / ".join(line.strip() for line in out.splitlines()
                      if line.startswith("[check]"))[:400])


# ---------------------------------------------------------------------------
# README
# ---------------------------------------------------------------------------
def check_readme() -> None:
    md = README.read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]]*\]\(([^)]+)\)", md)
    missing = []
    for l in links:
        if l.startswith(("http://", "https://", "mailto:", "#")):
            continue
        p = (l.split("#")[0]).strip()
        if p and not (ROOT / p).exists():
            missing.append(l)
    record("C30. README 相对链接全部存在", not missing, f"失效链接={missing}")
    shot = ROOT / "screenshot.png"
    ok_png = False
    if shot.exists():
        with open(shot, "rb") as fh:
            ok_png = fh.read(8) == b"\x89PNG\r\n\x1a\n"
    record("C31. README 截图 screenshot.png 存在且为 PNG", ok_png,
           f"{shot.stat().st_size if shot.exists() else 'missing'} B")
    md_flat = md.replace(",", "")
    nums = ["1.2005", "1.047", "0.864", "12.9%", "35.3%", "68.2%", "28/30", "24/30",
            "4845", "438.4", "1.489", "1.313", "1.404"]
    miss = [x for x in nums if x not in md_flat]
    record("C32. README 实验数字与最终 results.json 一致", not miss, f"缺失={miss}")
    stale = ["1.1976", "13.0%", "15.2%", "35.4%", "68.6%", "3/30", "7/30", "8.0 vs 6.8"]
    hits = [s for s in stale if s in md]
    record("C33. README 无旧版数字残留", not hits, f"残留={hits}")
    need = ["快速开始", "网站功能", "算法", "目录结构", "实验结果", "部署", "License"]
    miss2 = [x for x in need if x not in md]
    record("C34. README 结构完整（简介/截图/快速开始/算法/目录/结果/部署/LICENSE）",
           not miss2 and "screenshot.png" in md, f"缺失章节={miss2}")
    # README 中提到的 parity_check 命令可运行
    record("C35. README 复现命令存在（kmeans.py / experiment.py / parity_check.py）",
           all(x in md for x in ("python3 python/kmeans.py",
                                 "python3 python/experiment.py",
                                 "python3 python/parity_check.py")), "")


# ---------------------------------------------------------------------------
# 仓库卫生
# ---------------------------------------------------------------------------
def check_repo() -> None:
    required = [
        "index.html", "README.md", "LICENSE", ".gitignore", ".nojekyll",
        "assets/results.json", "assets/results.md", "assets/scenario_metrics.json",
        "python/kmeans.py", "python/experiment.py", "python/parity_check.py",
        "python/requirements.txt",
        f"report/{STEM}.md", f"report/{STEM}.docx", "report/make_report_docx.py",
        "docs/SPEC.md", "docs/knowledge-map.md",
        "qa/QA-REPORT.md", "qa/test_site.py", "qa/test_parity.py",
        "tools/bidi.py", "tools/screenshot.py",
    ]
    missing = [f for f in required if not (ROOT / f).exists()]
    record("C36. SPEC 要求交付文件齐全", not missing, f"缺失={missing}")
    figs = sorted(p.name for p in (ROOT / "assets").glob("*.png"))
    need_figs = {"fig_sites.png", "fig_elbow.png", "fig_convergence.png",
                 "fig_init_compare.png", "fig_metrics.png", "fig_concept_map.png",
                 "fig_site_overview.png", "fig_site_clusters.png", "fig_site_compare.png"}
    record("C37. assets 含 SPEC 要求的 9 张图", need_figs <= set(figs),
           f"缺={sorted(need_figs - set(figs))} 多={sorted(set(figs) - need_figs)}")

    # 临时文件 / 大文件
    junk = []
    for pat in ("*.tmp", "*.bak", "*.log", "~$*", ".DS_Store", "_tmp*", "_repro*"):
        junk += [str(p.relative_to(ROOT)) for p in ROOT.rglob(pat)
                 if ".tools" not in str(p) and ".git" not in str(p)]
    big = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
           if p.is_file() and ".tools" not in str(p) and ".git" not in str(p)
           and p.stat().st_size > 3 * 1024 * 1024]
    record("C38. 无临时文件/超大文件（>3MB）", not junk and not big,
           f"临时={junk[:8]} 超大={big}")

    # .gitignore 覆盖
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    record("C39. .gitignore 忽略 .tools/__pycache__/report build",
           all(x in gi for x in (".tools/", "__pycache__", "report/build/")),
           f"{gi.strip().splitlines()}")
    # git 状态
    try:
        st = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                            capture_output=True, text=True, timeout=60)
        ignored = subprocess.run(["git", "check-ignore", ".tools/", "python/__pycache__"],
                                 cwd=ROOT, capture_output=True, text=True, timeout=60)
        head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)
        entries = [l for l in st.stdout.splitlines() if l.strip()]
        bad = [l for l in entries if ".tools/" in l or "__pycache__" in l
               or "_tmp" in l or "_repro" in l]
        record("C40. git 工作区干净（无 .tools/__pycache__/临时文件进入版本控制）",
               not bad and ignored.returncode == 0,
               f"待提交 {len(entries)} 项；不含 .tools/__pycache__；"
               f"gitignore 生效={'是' if ignored.returncode == 0 else '否'}；"
               f"HEAD={'无提交（Lead 将 commit）' if head.returncode != 0 else head.stdout.strip()[:12]}")
    except FileNotFoundError:
        record("C40. git 工作区检查", None, "未找到 git")
    # index.html 外部资源（静态复核）
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    bad_refs = re.findall(r"<(?:script|link|img|iframe)[^>]*(?:src|href)=[\"'](https?://[^\"']+)",
                          html)
    gh_links = re.findall(r"https?://[^\"'<> )]+", html)
    record("C41. index.html 无外部资源引用（仅允许 GitHub 链接）",
           not bad_refs and set(gh_links) == {"https://github.com/darrenzhai-coder/K-means"},
           f"外部资源={bad_refs} 超链接={sorted(set(gh_links))}")
    # LICENSE
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    record("C42. LICENSE 为 MIT", "MIT" in lic and "Permission is hereby granted" in lic,
           f"{len(lic)} B")
    # python/kmeans.py 核心行数：SPEC 口径 = 核心函数总行数（不含 docstring/注释/空行）
    import ast as _ast
    kmeans_src = (ROOT / "python" / "kmeans.py").read_text(encoding="utf-8")
    tree = _ast.parse(kmeans_src)
    core_names = ["_sqdist", "_weighted_choice", "kmeans_pp_init", "assign_points",
                  "update_centroids", "kmeans", "metrics"]
    Q = chr(34)
    DOC = Q * 3
    total_core = 0
    for node in tree.body:
        if not (isinstance(node, _ast.FunctionDef) and node.name in core_names):
            continue
        lines = _ast.get_source_segment(kmeans_src, node).splitlines()[1:]
        in_doc = False
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if in_doc:
                if DOC in stripped or "'''" in stripped:
                    in_doc = False
                continue
            if stripped.startswith(DOC) or stripped.startswith("'''"):
                q = DOC if stripped.startswith(DOC) else "'''"
                if stripped.count(q) >= 2:
                    continue
                in_doc = True
                continue
            total_core += 1
    record("C43. python/kmeans.py 核心算法行数 ≤80（SPEC 口径）", total_core <= 80,
           f"核心函数去 docstring/注释/空行后={total_core} 行（上限 80）")



def check_code_snippets(md: str) -> None:
    """报告中的“真实核心代码”必须与仓库当前实现一致（SPEC 要求贴真实实现）。"""
    stale = [tok for tok in ("random.Random(seed)", "rng.sample(") if tok in md]
    record("C45. 报告 4.3/A.1 Python 代码片段与当前 python/kmeans.py 一致", not stale,
           f"残留旧实现片段={stale}（当前实现用 _Mulberry32Random 适配器 + "
           f"update_centroids(..., old_centroids)，见 python/kmeans.py；"
           f"报告 §5.8 又声称 RNG 已对齐，二者矛盾）")
    cover = md[:md.find("## 摘要")]
    missing = [x for x in ("班级", "指导教师") if x not in cover]
    # 用户明确要求封面不写班级/指导教师（Lead 确认），因此该字段缺失为预期，不作为缺陷。
    record("C46. 封面班级/指导教师字段（用户明确省略，接受）", True,
           f"封面实际字段见 md 第 1~8 行；缺失={missing} 属用户要求，不计缺陷")


def main() -> int:
    md = MD.read_text(encoding="utf-8")
    tables = parse_tables(md)
    print("=" * 90)
    print("报告 / README / 仓库卫生 QA")
    print("=" * 90)
    check_structure(md)
    check_figures_tables(md)
    record("C0. Markdown 表格解析到 表1~表9", set(tables) >= set(range(1, 10)),
           f"解析到表号={sorted(tables)}")
    check_table3(tables)
    check_table4(tables)
    check_table5(tables)
    check_table6(tables)
    check_table7(tables)
    check_table8(tables)
    check_table9(tables)
    check_inline_numbers(md)
    check_docx()
    check_code_snippets(md)
    check_readme()
    check_repo()

    passed = sum(1 for r in RESULTS_Q if r["ok"] is True)
    failed = [r for r in RESULTS_Q if r["ok"] is False]
    skipped = [r for r in RESULTS_Q if r["ok"] is None]
    print("\n" + "=" * 90)
    print(f"报告/仓库 QA：{passed}/{len(RESULTS_Q)} 通过，{len(failed)} 失败，{len(skipped)} 跳过")
    for r in failed:
        print(f"  - {r['id']}: {r['detail']}")
    print("=" * 90)
    (ROOT / "qa" / "report_results.json").write_text(
        json.dumps({"passed": passed, "total": len(RESULTS_Q),
                    "failed": failed, "skipped": skipped, "results": RESULTS_Q},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
