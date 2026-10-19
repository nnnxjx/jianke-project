"""把 probe 采集的 JSON 清洗成直观的 Excel 报表（子表形式）。

用法：
    python report_fields.py                      # 用默认 JSON
    python report_fields.py --json xxx.json      # 指定 JSON
    python report_fields.py --no-per-category    # 不生成「每分类一个 sheet」

产物（probe/report-<类目>.xlsx），四类工作表：
    ① 总览       一行一个分类：字段数 / 必填数 / 下拉数 / 采集成功率
    ② 必填矩阵   一行一个分类，必填字段作列，一眼看出哪些类目缺哪些必填项
    ③ 下拉选项   按字段聚合：出现在多少分类、选项是否一致、选项并集
    ④ 分类明细   每个分类一个子表：字段 / 必填 / 控件 / 可选项（单元格内换行）
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
DEFAULT_JSON = HERE / "probe" / "required-fields-医疗保健-保健器械.json"

# Excel 样式
HDR_FILL = PatternFill(start_color="FF305496", end_color="FF305496", fill_type="solid")
HDR_FONT = Font(color="FFFFFFFF", bold=True, size=11)
REQ_FONT = Font(color="FF9C0006", bold=True)
OPT_FONT = Font(color="FF44546A")
TITLE_FONT = Font(bold=True, size=12)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center")
THIN = Side(style="thin", color="FFBFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

SHEET_NAME_MAX = 31
ILLEGAL_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


def sanitize_sheet_name(name, used):
    """Excel 表名限制：≤31 字符，且不能含 []:*?/\\ 。"""
    clean = ILLEGAL_SHEET_CHARS.sub("_", name).strip() or "sheet"
    # 取末段更易读（"医疗保健 > 保健器械 > 养生器械" → "养生器械"）
    tail = clean.split(">")[-1].strip()
    candidate = tail[:SHEET_NAME_MAX]
    # 重名时追加序号
    base, n = candidate, 2
    while candidate.lower() in used:
        suffix = f"~{n}"
        candidate = base[:SHEET_NAME_MAX - len(suffix)] + suffix
        n += 1
    used.add(candidate.lower())
    return candidate


def style_header(sheet, row=1):
    for cell in sheet[row]:
        if cell.value is not None:
            cell.fill, cell.font, cell.alignment, cell.border = (
                HDR_FILL, HDR_FONT, CENTER, BORDER)


def autosize(sheet, widths):
    for i, w in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = w


def load(json_path):
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"JSON 结构不对，期望 dict，得到 {type(data).__name__}")
    return data


def collect_stats(entry):
    """从一个分类条目里统计字段数、必填数、下拉数、采集成功数。"""
    fields = entry.get("fields") or []
    required = [f for f in fields if f.get("required")]
    dropdowns = [f for f in fields if f.get("enumIdx") is not None]
    got = [f for f in dropdowns if f.get("options")]
    return {
        "fields": len(fields),
        "required": len(required),
        "required_labels": [f.get("label", "") for f in required],
        "dropdowns": len(dropdowns),
        "got": len(got),
        "got_labels": [f.get("label", "") for f in got],
        "empty_labels": [f.get("label", "") for f in dropdowns if not f.get("options")],
    }


def sheet_overview(wb, data):
    """① 总览：一行一个分类。"""
    sheet = wb.create_sheet("总览")
    sheet.append(["序号", "分类路径", "字段数", "必填数", "下拉数",
                  "采集成功", "成功率", "未采到的下拉"])
    for i, (cat, entry) in enumerate(data.items(), 1):
        if "error" in entry:
            sheet.append([i, cat, "", "", "", "", "", f"采集失败: {entry['error']}"])
            continue
        s = collect_stats(entry)
        rate = f"{s['got'] / s['dropdowns']:.0%}" if s["dropdowns"] else "-"
        sheet.append([i, cat, s["fields"], s["required"], s["dropdowns"],
                      s["got"], rate, "、".join(s["empty_labels"])])
    style_header(sheet)
    sheet.freeze_panes = "A2"
    autosize(sheet, [6, 46, 9, 9, 9, 10, 9, 40])
    return sheet


def sheet_matrix(wb, data):
    """② 必填矩阵：行=分类，列=必填字段（并集），值=●必填 / ○选填 / 空。"""
    # 只统计成功采集的分类
    ok = {c: e for c, e in data.items() if "error" not in e}
    counter = defaultdict(int)
    for entry in ok.values():
        for f in entry.get("fields") or []:
            if f.get("required"):
                counter[f.get("label", "")] += 1
    # 出现次数多的排前面，同一字段在同一分类只算一次
    columns = sorted(counter, key=lambda x: (-counter[x], x))

    sheet = wb.create_sheet("必填矩阵")
    sheet.append(["分类路径"] + columns)
    for cat, entry in ok.items():
        required = {f.get("label") for f in entry.get("fields") or [] if f.get("required")}
        present = {f.get("label") for f in entry.get("fields") or []}
        row = [cat]
        for col in columns:
            if col in required:
                row.append("●")
            elif col in present:
                row.append("○")
            else:
                row.append("")
        sheet.append(row)
    style_header(sheet)
    sheet.freeze_panes = "B2"
    autosize(sheet, [46] + [14] * len(columns))

    # ● 标红加粗，○ 灰色
    for r in range(2, sheet.max_row + 1):
        for c in range(2, len(columns) + 2):
            cell = sheet.cell(row=r, column=c)
            cell.alignment = CENTER
            if cell.value == "●":
                cell.font = REQ_FONT
            elif cell.value == "○":
                cell.font = Font(color="FFA6A6A6")
    # 图例
    legend = sheet.max_row + 2
    sheet.cell(row=legend, column=1, value="● = 必填    ○ = 选填    空 = 该分类无此字段")
    sheet.cell(row=legend, column=1).font = TITLE_FONT
    return sheet


def sheet_templates(wb, data):
    """③ 字段模板：同一模板下有哪些类目、必填项是否一致。"""
    groups = defaultdict(list)
    for cat, entry in data.items():
        if "error" in entry:
            continue
        groups[entry.get("template") or "(未采集到模板)"].append((cat, entry))

    sheet = wb.create_sheet("字段模板")
    sheet.append(["字段模板", "类目数", "类目列表", "必填字段是否一致",
                  "公共必填字段", "各模板特有必填字段"])
    for tpl in sorted(groups, key=lambda t: (t == "(未采集到模板)", t)):
        members = groups[tpl]
        req_sets = [{f.get("label") for f in e.get("fields") or [] if f.get("required")}
                    for _, e in members]
        common = set.intersection(*req_sets) if req_sets else set()
        union = set.union(*req_sets) if req_sets else set()
        extra = union - common
        consistent = "一致" if all(s == req_sets[0] for s in req_sets) else "不一致"
        sheet.append([
            tpl,
            len(members),
            "\n".join(f"· {c}" for c, _ in members),
            consistent,
            "\n".join(f"· {x}" for x in sorted(common)),
            "\n".join(f"· {x}" for x in sorted(extra)),
        ])
    style_header(sheet)
    sheet.freeze_panes = "A2"
    autosize(sheet, [14, 9, 60, 15, 46, 40])
    for r in range(2, sheet.max_row + 1):
        for c in (3, 5, 6):
            sheet.cell(row=r, column=c).alignment = WRAP
    return sheet


def sheet_options(wb, data):
    """④ 下拉枚举：按字段聚合，看选项在各类目是否一致。"""
    by_field = defaultdict(dict)
    for cat, entry in data.items():
        if "error" in entry:
            continue
        for f in entry.get("fields") or []:
            if f.get("enumIdx") is not None:
                by_field[f.get("label", "")][cat] = f.get("options") or []

    sheet = wb.create_sheet("下拉枚举")
    sheet.append(["字段", "出现分类数", "选项一致?", "选项并集", "不一致的分类"])
    for label in sorted(by_field, key=lambda x: -len(by_field[x])):
        per_cat = by_field[label]
        non_empty = {c: o for c, o in per_cat.items() if o}
        if not non_empty:
            sheet.append([label, len(per_cat), "全部未采到", "", ""])
            continue
        base_cat = max(non_empty, key=lambda c: len(non_empty[c]))
        base = non_empty[base_cat]
        same = [c for c, o in non_empty.items() if o == base]
        diff = [c for c, o in non_empty.items() if o != base]
        union = list(dict.fromkeys([x for o in non_empty.values() for x in o]))
        sheet.append([
            label,
            f"{len(non_empty)}/{len(per_cat)}",
            "一致" if not diff else f"{len(same)}/{len(non_empty)} 一致",
            "\n".join(f"· {x}" for x in union),
            "\n".join(diff) if diff else "",
        ])
    style_header(sheet)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:E{sheet.max_row}"
    autosize(sheet, [22, 12, 16, 70, 46])
    for r in range(2, sheet.max_row + 1):
        for c in (4, 5):
            sheet.cell(row=r, column=c).alignment = WRAP
            sheet.cell(row=r, column=c).font = OPT_FONT
    return sheet


def sheet_per_category(wb, data):
    """④ 分类明细：每个分类一个子表。"""
    used = set()
    for cat, entry in data.items():
        name = sanitize_sheet_name(cat, used)
        sheet = wb.create_sheet(name)
        if "error" in entry:
            sheet.append(["该分类采集失败", entry.get("error", "")])
            style_header(sheet)
            autosize(sheet, [22, 90])
            continue

        sheet.append(["分类", cat])
        sheet.cell(row=1, column=1).font = TITLE_FONT
        sheet.append([])
        sheet.append(["字段", "必填", "控件", "分组", "可选项"])
        style_header(sheet, row=3)

        for f in entry.get("fields") or []:
            opts = f.get("options") or []
            is_dropdown = f.get("enumIdx") is not None
            if is_dropdown and not opts:
                opt_text = "（未采到）"
            elif opts:
                opt_text = "\n".join(f"· {x}" for x in opts)
            else:
                opt_text = ""
            sheet.append([
                f.get("label", ""),
                "必填" if f.get("required") else "选填",
                f.get("control", ""),
                f.get("group", ""),
                opt_text,
            ])
            row = sheet.max_row
            if f.get("required"):
                sheet.cell(row=row, column=2).font = REQ_FONT
            if opts:
                sheet.cell(row=row, column=5).alignment = WRAP
                sheet.cell(row=row, column=5).font = OPT_FONT

        # 提交校验发现的额外必填项
        for err in entry.get("submitErrors") or []:
            sheet.append([err, "提交校验卡住", "", "", ""])
            sheet.cell(row=sheet.max_row, column=2).font = Font(color="FF9C6500", bold=True)

        sheet.freeze_panes = "A4"
        autosize(sheet, [26, 12, 12, 10, 66])
    return len(used)


def main():
    parser = argparse.ArgumentParser(description="把 probe 采集结果清洗成直观 Excel")
    parser.add_argument("--json", default=str(DEFAULT_JSON), help="采集结果 JSON 路径")
    parser.add_argument("--out", default=None, help="输出 xlsx 路径（默认按 JSON 名生成）")
    parser.add_argument("--no-per-category", action="store_true",
                        help="不生成「每分类一个子表」（分类很多时文件更小）")
    args = parser.parse_args()

    json_path = Path(args.json)
    if not json_path.exists():
        raise SystemExit(f"JSON 不存在: {json_path}")
    data = load(json_path)

    out_path = Path(args.out) if args.out else (
        HERE / "probe" / f"report-{json_path.stem.replace('required-fields-', '')}.xlsx")

    wb = Workbook()
    wb.remove(wb.active)          # 去掉默认空表
    sheet_overview(wb, data)
    sheet_matrix(wb, data)
    sheet_templates(wb, data)
    sheet_options(wb, data)
    per = 0
    if not args.no_per_category:
        per = sheet_per_category(wb, data)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)

    ok = sum(1 for e in data.values() if "error" not in e)
    print(f"已生成: {out_path}")
    print(f"  分类 {len(data)} 个（成功 {ok}，失败 {len(data) - ok}）")
    print("  工作表: 总览 / 必填矩阵 / 字段模板 / 下拉枚举"
          + (f" / {per} 个分类子表" if per else ""))
    no_tpl = sum(1 for e in data.values() if not e.get("template"))
    if no_tpl:
        print(f"  注意: {no_tpl} 个分类没有「字段模板」数据，"
              f"需在采集时记录（见 probe_required_fields.py 的 template 采集）")


if __name__ == "__main__":
    main()
