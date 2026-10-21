"""把 probe 采集的 JSON 清洗成三张子表：必填矩阵 / 字段模板 / 下拉枚举。

用法：
    python report_matrix.py                        # 用默认 JSON
    python report_matrix.py --json xxx.json        # 指定 JSON
    python report_matrix.py --out xxx.xlsx         # 指定输出

与 report_fields.py 的分工：
    report_fields.py  偏明细（总览、字段明细、每分类一个子表）
    report_matrix.py  偏汇总决策（本文件），一眼看出：
                      ① 哪些必填项是普遍要求的、哪些只属于特定类目
                      ② 哪些类目字段结构相同（同模板）——可复用同一套填表逻辑
                      ③ 哪些下拉的选项能全局共用、哪些必须按类目配置

「字段模板」说明：
    JSON 里没有京东的模板号，这里用「必填字段集合」聚类推导（T01、T02…）。
    模板相同 => 必填字段必然相同，所以必填集合一致即可归为同组，
    按组内类目数降序编号。若采集端将来记录了真实模板号
    （entry["template"]），会自动优先使用。
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
DEFAULT_JSON = HERE / "probe" / "required-fields-营养保健.json"

HDR_FILL = PatternFill(start_color="FF305496", end_color="FF305496", fill_type="solid")
HDR_FONT = Font(color="FFFFFFFF", bold=True, size=11)
REQ_FONT = Font(color="FF9C0006", bold=True)
OPT_FONT = Font(color="FF44546A")
GRAY_FONT = Font(color="FFA6A6A6")
NOTE_FONT = Font(bold=True, size=11)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center")
THIN = Side(style="thin", color="FFBFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

# 「下拉枚举」表里单个单元格最多显示多少个字符的选项（超出截断，
# 完整值在 JSON 的 options 字段里）
OPTION_CELL_MAX = 300

# 「下拉枚举」表要排除的字段：已知采错或无意义的下拉。
#   - 是否包含企业用户：定位漂移，采到的是「商品支付时效」的选项
#   - 型号：定位漂移，采到的是「品牌」的选项（型号实际是输入框）
# 若后续确认其他字段也采错，加进来即可（只影响报表，不动 JSON 原始数据）。
IGNORED_FIELDS = ("是否包含企业用户", "型号")

# 「是否」型字段采到了非是非选项 → 说明点到了别的下拉。
# 例：是否海外可售 采到 34 个省名（实际是发货地的浮层）。
def looks_mislabeled(label, opts):
    """是否型字段的选项不是 是/否 → 判定为采错。"""
    if not label.startswith("是否") or not opts:
        return False
    # 末尾的「未找到合适的选项， 去提报」是正常伴生项，剔掉再判断
    real = [o for o in opts if "未找到" not in o]
    return bool(real) and not set(real) <= {"是", "否"}


def style_header(sheet, row=1):
    for cell in sheet[row]:
        if cell.value is not None:
            cell.fill, cell.font, cell.alignment, cell.border = (
                HDR_FILL, HDR_FONT, CENTER, BORDER)


def autosize(sheet, widths):
    for i, w in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = w


def derive_templates(data):
    """按必填字段集合聚类，推导字段模板编号（T01、T02…）。"""
    groups = defaultdict(list)
    for cat, entry in data.items():
        if "error" in entry:
            continue
        key = tuple(sorted(f.get("label") for f in entry.get("fields") or []
                           if f.get("required")))
        groups[key].append(cat)
    # 组内类目多的排前面，拿小编号
    ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    tpl_of = {}
    for i, (_key, cats) in enumerate(ordered, 1):
        for cat in cats:
            tpl_of[cat] = f"T{i:02d}"
    # 采集端若记录了真实模板号，优先使用
    for cat, entry in data.items():
        if entry.get("template"):
            tpl_of[cat] = entry["template"]
    return tpl_of


def sheet_matrix(wb, data, tpl_of):
    """① 必填矩阵：一行一个分类，每个必填字段占一个单元格。

    列头不写具体字段名（字段并集有几十个，写成宽表反而看不出重点），
    改用「必填1 / 必填2 / ...」，每个分类的必填字段按出现频率排序后依次填入，
    因此同列大概率是同一字段，便于横向对比。
    """
    ok = {c: e for c, e in data.items() if "error" not in e}

    # 字段出现频率：用于让同列尽量对齐到同一字段
    freq = defaultdict(int)
    for entry in ok.values():
        for f in entry.get("fields") or []:
            if f.get("required"):
                freq[f.get("label", "")] += 1

    rows = []
    for cat, entry in ok.items():
        req = [f.get("label", "") for f in entry.get("fields") or [] if f.get("required")]
        req.sort(key=lambda x: (-freq[x], x))
        rows.append((cat, req))
    # 必填少的排前面：这类类目最容易先跑通
    rows.sort(key=lambda r: (len(r[1]), r[0]))
    max_req = max((len(r[1]) for r in rows), default=0)

    sheet = wb.create_sheet("必填矩阵")
    sheet.append(["类目", "必填数"] + [f"必填{i}" for i in range(1, max_req + 1)])
    for cat, req in rows:
        sheet.append([cat, len(req)] + req + [""] * (max_req - len(req)))

    style_header(sheet)
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(max_req + 2)}{sheet.max_row}"
    autosize(sheet, [58, 9] + [20] * max_req)
    for r in range(2, sheet.max_row + 1):
        sheet.cell(row=r, column=2).alignment = CENTER

    note = sheet.max_row + 2
    sheet.cell(row=note, column=1,
               value="每列 = 该类目的第 N 个必填字段；按出现频率排序，同列多为同一字段")
    sheet.cell(row=note, column=1).font = NOTE_FONT
    return sheet


def sheet_templates(wb, data, tpl_of):
    """② 字段模板：必填结构相同的类目归为一组（一行一组）。"""
    groups = defaultdict(list)
    for cat, entry in data.items():
        if "error" in entry:
            continue
        groups[tpl_of.get(cat, "?")].append((cat, entry))

    sheet = wb.create_sheet("字段模板")
    sheet.append(["模板组", "类目数", "组内类目", "公共必填字段", "组内差异字段"])
    for i, tpl in enumerate(sorted(groups), 1):
        members = groups[tpl]
        req_sets = [{f.get("label") for f in e.get("fields") or [] if f.get("required")}
                    for _cat, e in members]
        common = set.intersection(*req_sets) if req_sets else set()
        union = set.union(*req_sets) if req_sets else set()
        extra = union - common
        sheet.append([
            f"组{i}",
            len(members),
            "\n".join(f"· {c}" for c, _ in members),
            "、".join(sorted(common)),
            "、".join(sorted(extra)) or "（无差异）",
        ])
    style_header(sheet)
    sheet.freeze_panes = "A2"
    autosize(sheet, [10, 9, 62, 70, 40])
    for r in range(2, sheet.max_row + 1):
        for c in (3, 4, 5):
            sheet.cell(row=r, column=c).alignment = WRAP
    return sheet


def sheet_enums(wb, data, tpl_of):
    """③ 下拉枚举：按「字段 + 选项值」分组，选项相同的分类合并成一行。

    发货地这类选项在几十个分类完全一致的下拉，不该重复占几十行；
    按 (字段, 选项) 归组后，一组一行，末列给出覆盖了哪些类目。
    选项真有差异的字段（如治疗原理）会自然拆成多行，一眼看出差异。
    """
    # (字段, 排序后选项) -> {"display": 原始顺序的选项, "cats": [类目]}
    # 分组键用排序后的选项，消除采集时的顺序抖动——
    # 「国产、进口」与「进口、国产」本是同一组，不排序会被拆成两行。
    # 显示仍用首次出现的原始顺序，保留「1年质保、2年质保…」这类逻辑序。
    groups = {}
    dropped = []
    for cat, entry in data.items():
        if "error" in entry:
            continue
        for f in entry.get("fields") or []:
            if f.get("enumIdx") is None:
                continue
            label = f.get("label", "")
            if label in IGNORED_FIELDS:
                continue
            opts = f.get("options") or []
            if not opts:
                continue
            if looks_mislabeled(label, opts):
                dropped.append((cat, label))
                continue
            key = (label, tuple(sorted(opts)))
            if key not in groups:
                groups[key] = {"display": list(opts), "cats": []}
            groups[key]["cats"].append(cat)

    if dropped:
        by_label = defaultdict(int)
        for _cat, label in dropped:
            by_label[label] += 1
        detail = "、".join(f"{k}({v} 个分类)" for k, v in sorted(by_label.items()))
        print(f"  下拉枚举已排除 {len(dropped)} 行（字段采错，选项不是应为的是/否）: {detail}")

    rows = [(label, len(g["display"]), g["display"], len(g["cats"]), g["cats"])
            for (label, _key), g in groups.items()]
    # 覆盖分类数多的排前面：这类是通用选项，优先关注
    rows.sort(key=lambda r: (-r[3], r[0]))

    sheet = wb.create_sheet("下拉枚举")
    sheet.append(["字段", "选项数", "选项", "覆盖分类数", "覆盖类目"])
    for label, count, opts, ncat, cats in rows:
        text = "、".join(opts)
        if len(text) > OPTION_CELL_MAX:
            text = text[:OPTION_CELL_MAX] + f" …（共 {count} 项，完整见 JSON）"
        cat_text = "、".join(sorted(cats))
        if len(cat_text) > OPTION_CELL_MAX:
            cat_text = "、".join(sorted(cats)[:20]) + f" …（共 {ncat} 个）"
        sheet.append([label, count, text, ncat, cat_text])

    style_header(sheet)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:E{sheet.max_row}"
    autosize(sheet, [20, 9, 82, 12, 62])
    for r in range(2, sheet.max_row + 1):
        sheet.cell(row=r, column=2).alignment = CENTER
        sheet.cell(row=r, column=4).alignment = CENTER
        sheet.cell(row=r, column=3).alignment = WRAP
        sheet.cell(row=r, column=5).alignment = WRAP

    note = sheet.max_row + 2
    sheet.cell(row=note, column=1,
               value="选项完全相同的分类已合并为一行；同一字段出现多行 = 各类目选项有差异")
    sheet.cell(row=note, column=1).font = NOTE_FONT
    return sheet


def main():
    parser = argparse.ArgumentParser(description="采集结果 -> 三张汇总子表")
    parser.add_argument("--json", default=str(DEFAULT_JSON), help="采集结果 JSON")
    parser.add_argument("--out", default=None, help="输出 xlsx 路径")
    args = parser.parse_args()

    json_path = Path(args.json)
    if not json_path.exists():
        raise SystemExit(f"JSON 不存在: {json_path}")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"JSON 结构不对，期望 dict，得到 {type(data).__name__}")

    tpl_of = derive_templates(data)
    out_path = Path(args.out) if args.out else (
        HERE / "probe" / f"京东-{json_path.stem.replace('required-fields-', '')}.xlsx")

    wb = Workbook()
    wb.remove(wb.active)              # 去掉默认空表
    sheet_matrix(wb, data, tpl_of)
    sheet_templates(wb, data, tpl_of)
    sheet_enums(wb, data, tpl_of)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)

    ok = sum(1 for e in data.values() if "error" not in e)
    print(f"已生成: {out_path}")
    print(f"  分类 {len(data)} 个（成功 {ok}，失败 {len(data) - ok}）")
    print(f"  按必填结构归为 {len(set(tpl_of.values()))} 组")
    print("  工作表: 必填矩阵 / 字段模板 / 下拉枚举")


if __name__ == "__main__":
    main()
