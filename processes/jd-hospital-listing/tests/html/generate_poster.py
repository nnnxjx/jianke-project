"""
WeasyPrint 批量海报生成脚本
纯 Python，无需浏览器：HTML+CSS → PDF → PNG (800x800)
"""
import csv
import os
import fitz  # pymupdf
from jinja2 import Template
from weasyprint import HTML

# ========== 配置 ==========
OUTPUT_DIR = "output"
TEMPLATE_FILE = "1.html"
CSV_FILE = "data.csv"
POSTER_SIZE = (800, 800)  # 宽, 高 (像素)
# ==========================

def html_to_png(html_str: str, output_png: str):
    """
    将 HTML 字符串渲染为 PNG 图片
    流程: WeasyPrint 渲染为 PDF → pymupdf 转 PNG
    """
    tmp_pdf = "_tmp_render.pdf"

    # 1. WeasyPrint 生成 PDF
    HTML(string=html_str, base_url=os.getcwd()).write_pdf(tmp_pdf)

    # 2. pymupdf 打开 PDF，第一页转 PNG
    doc = fitz.open(tmp_pdf)
    page = doc[0]

    # 计算缩放比例：800px 对应 PDF 页面尺寸
    # PDF 默认 72dpi，我们要输出 800px 宽
    zoom = POSTER_SIZE[0] / page.rect.width
    mat = fitz.Matrix(zoom, zoom)

    pix = page.get_pixmap(matrix=mat, alpha=False)
    pix.save(output_png)

    doc.close()
    os.remove(tmp_pdf)


def main():
    # 创建输出目录
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    # 读取 HTML 模板
    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        tpl = Template(f.read())

    # 读取 CSV 数据并逐行生成
    with open(CSV_FILE, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 渲染模板
            html_content = tpl.render(**row)

            # 生成安全文件名
            safe_name = "".join(c for c in row["drug_name"] if c not in r'\/:*?"<>|')
            output_path = os.path.join(OUTPUT_DIR, f"{safe_name}.png")

            # 渲染并输出 PNG
            html_to_png(html_content, output_path)

            print(f"✅ 生成成功：{output_path}")

    print(f"\n🎉 全部完成！图片在 {OUTPUT_DIR}/ 文件夹")


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
