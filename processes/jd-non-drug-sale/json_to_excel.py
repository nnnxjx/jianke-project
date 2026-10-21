# -*- coding: utf-8 -*-
"""把 probe/required-fields.json 转成 Excel（矩阵式：一行一个分类，字段作列）。

两个工作表：
  必填矩阵 —— 一行一个分类，每个字段一列；「必填」单元格浅红填充 + 深红加粗，
              「必填*」为仅提交校验才发现（页面没标星），用琥珀色区分。
  字段明细 —— 一行一个字段（原扁平格式），便于筛选和程序处理。
"""
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
SRC = HERE / "probe" / "required-fields.json"
DST = HERE / "probe" / "required-fields.xlsx"

# Excel 经典条件格式配色
RED_FILL = PatternFill(start_color="FFFFC7CE", end_color="FFFFC7CE", fill_type="solid")
RED_FONT = Font(color="FF9C0006", bold=True)
AMBER_FILL = PatternFill(start_color="FFFFE699", end_color="FFFFE699", fill_type="solid")
AMBER_FONT = Font(color="FF9C6500", bold=True)


def collect_columns(results):
    """收集所有分类出现过的字段（并集），出现次数多的排前面。"""
    counter = {}
    for entry in results.values():
        for f in entry.get("fields", []):
            label = f.get("label", "")
            if label:
                counter[label] = counter.get(label, 0) + 1
    return sorted(counter, key=lambda x: (-counter[x], x))


def build_matrix_sheet(workbook, results, columns):
    """Sheet1：一行一个分类，字段作列，必填标红。"""
    sheet = workbook.active
    sheet.title = "必填矩阵"
    sheet.append(["类目"] + columns + ["提交校验提示"])

    for cat, entry in results.items():
        submit_errors = entry.get("submitErrors") or []
        if "error" in entry:
            sheet.append([cat, entry.get("error", "")] + [""] * len(columns)
                         + ["; ".join(submit_errors)])
            continue
        lookup = {f["label"]: f for f in entry["fields"] if f.get("label")}
        row = [cat]
        for col in columns:
            field = lookup.get(col)
            if field is None:
                row.append("")              # 该分类没有这个字段
            elif field.get("required"):
                row.append("必填")
            elif any(col in str(e) for e in submit_errors):
                row.append("必填*")          # 页面没标星，但提交校验卡它
            else:
                row.append("选填")
        row.append("; ".join(submit_errors))
        sheet.append(row)

    # 标红/标琥珀
    for r in range(2, sheet.max_row + 1):
        for c in range(2, len(columns) + 2):
            cell = sheet.cell(row=r, column=c)
            if cell.value == "必填":
                cell.fill, cell.font = RED_FILL, RED_FONT
            elif cell.value == "必填*":
                cell.fill, cell.font = AMBER_FILL, AMBER_FONT

    sheet.freeze_panes = "B2"                       # 锁定类目列与表头行
    sheet.column_dimensions["A"].width = 48
    for c in range(2, len(columns) + 3):
        sheet.column_dimensions[get_column_letter(c)].width = 11
    return sheet


def build_detail_sheet(workbook, results):
    """Sheet2：一行一个字段（扁平格式），便于筛选与程序处理。"""
    sheet = workbook.create_sheet("字段明细")
    sheet.append(["类目", "字段", "必填", "控件", "分组", "备注"])
    for cat, entry in results.items():
        if "error" in entry:
            sheet.append([cat, "", "", "", "", entry.get("error", "")])
            continue
        for f in entry.get("fields", []):
            sheet.append([
                cat,
                f.get("label", ""),
                "是" if f.get("required") else "否",
                f.get("control", ""),
                f.get("group", ""),
                "",
            ])
        for err in entry.get("submitErrors", []):
            sheet.append([cat, err, "提交校验", "", "", ""])
    sheet.freeze_panes = "A2"
    sheet.column_dimensions["A"].width = 48
    sheet.column_dimensions["B"].width = 22
    return sheet


def main():
    data = json.loads(SRC.read_text(encoding="utf-8")) if SRC.exists() else {}
    columns = collect_columns(data)

    workbook = Workbook()
    build_matrix_sheet(workbook, data, columns)
    build_detail_sheet(workbook, data)
    workbook.save(DST)

    print(f"已生成: {DST}")
    print(f"共 {len(data)} 个分类，{len(columns)} 个字段列")
    for cat, entry in data.items():
        if "error" in entry:
            print(f"  [失败] {cat}: {entry['error']}")
        else:
            req = [f["label"] for f in entry["fields"] if f.get("required")]
            print(f"  [OK] {cat}: {len(entry['fields'])} 字段 / 必填 {len(req)}")


if __name__ == "__main__":
    main()
