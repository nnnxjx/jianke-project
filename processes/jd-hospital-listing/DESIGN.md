# 京东医院店上架 设计文档

> 本流程整体为零依赖独立子项目，仅沿用 MVP 运行约定（浏览器 launch 模式、SELECTORS 可覆盖、结果写回）。**例外**：「禁售 + 控价」前置检查直接复用仓库级 `src/common/service`（`banned_channel` + `price_precheck`），因此运行/测试需能访问仓库 `src` 并安装 `pandas`。该依赖由「复用公共模块」决策显式引入，检查逻辑与仓库其他上架流程（jd_drug_sale / pdd / kuaishou / tmall）保持一致。

## 1. 业务语义

在京东商家后台上架「药品便民预约核销卡（到店服务 / 电子卡）」。核心约束：

- 类目固定：`医药 > 药品卡药品 > 便民预约核销卡 > 其他便民预约核销卡`。
- 商品类型 = 到店服务；类别 = 电子卡；服务类型 = 不选择门店。
- 标题固定格式：`【付款后联系客服】<药品名称> <规格> 挂号诊疗拿药预约服务`（红字不可改，药品名称置于中间）。
- 单卡面值惯例填成本价；门店组固定启石医院；核销时间固定 30 天。
- 主图与详情图**直接调接口获取**：`GET {productApiBase}{商品ID}` → `mainData.product.productImageUrl`（主图）、`mainData.product.productImageList`（详情图）。如需模板化再套「京东主图模板」生成 JFS；主图类目选「药品卡固定图片」且顺序不可乱；详情页图片顺序固定。

## 2. 流程语义与步骤映射

| SOP 步 | 方法 | 说明 |
| --- | --- | --- |
| 0 | `build_preflight` / `preflight.check` / `price_check_row` | 上架前调接口：禁售名单拦截 + 最低限价控价；任一不通过则标记 `BLOCKED` 并跳过该商品，不中断整体流程（fail-closed） |
| 1 | `start_listing` / `select_category` | 进入类目选择页，按固定路径选类目，点下一步 |
| 2 | `fill_title` | 固定格式标题 |
| 3 | `fill_brand_item` | 品牌、货号=商品ID、类别=电子卡、单卡面值=成本价 |
| 4-6 | `prepare_main_image`（经 `ImageTool`） | 接口取主图（可选套模板→生成 JFS） |
| 7 | `upload_main_image` | 用主图链接上传 |
| 8 | `set_main_image_category` | 主图类目=药品卡固定图片 |
| 9 | `fill_spec_sku` | 规格（多盒装可选）、SKU 价格/库存/商家SKU |
| 10 | `add_detail_images` | 详情页图片（优先 Excel，否则接口 `productImageList`） |
| 11 | `set_store_group` | 门店组=启石医院、核销时间=30天 |
| 12 | `other_settings_and_save` | 其他设置→服务类型=不选择门店→保存 |

幂等：本流程不做幂等/去重，无检查点；每商品处理完即写回 `结果` 列与 `result.json`。

## 3. 模块结构

```
src/
  main.py            # 入口：参数解析、模式分发、商品循环、结果写回
  modules/
    runtime.py       # 工作目录锁 + 结果写出（无检查点）
    catalog.py       # Excel 读取、字段映射、标题拼装、结果写回
    image_tool.py    # 接口取图 / 套模板 / 生成 JFS（接口取图已实现，JFS 待联调）
    precheck.py      # 禁售+控价前置检查（复用 common.service，DrissionPage 读店铺名，懒加载 import）
  workflows/
    jd.py            # JdPage：12 步页面对象，SELECTORS 集中可覆盖
tests/               # catalog / image_tool 单测
```

## 4. 配置与契约

- `rpa.yaml`：`code=jd-hospital-listing`，`browsers.allowed=[chrome, sincerely]`，`browser.type.enum=[chrome, sincerely]`，`productApiBase` 默认 `https://fe-acgi.jianke.com/v2/products/`（**唯一**取图接口，不做任何回退/兜底），输出 `schemas/result.json`。
- `pyproject.toml`：依赖 `DrissionPage==4.1.1.4 / openpyxl==3.1.5 / Pillow==11.1.0 / requests==2.32.3 / rpa-sdk==0.2.0 / pandas==2.2.3`；其中 `pandas` 仅因复用 `common.service.price_precheck` 引入（其顶层 import pandas）。
- 浏览器：`sincerely` 需显式 `executablePath`（Sincerely Chromium）。

## 5. 待联调项（影响真实上架）

1. `workflows/jd.py` 全部 SELECTORS（类目搜索/下一步、各输入框、下拉、提交按钮）。
2. `select_category` 的列逐级点选兜底（当前仅实现搜索+路径匹配）。
3. `modules/image_tool.py`：接口取图（`fetch_product` / `main_image_url` / `detail_image_urls`）已实现；`generate_jfs` 已实现「跳转到京东主图模板工具（ling.jd.com 羚珑）上传商品图并生成 JFS」的骨架，但工具内交互选择器（`self.selectors` 中 `designEditor` / `designUpload` / `designGenerateJfs` / `designJfsLink`）仍待联调按真实页面校正；`compose_template` 的模板坐标与文字位置待联调。
4. 详情图上传控件与顺序约束、主图类目/门店组/服务类型的下拉文案。

所有待联调点均用 `TODO(联调)` 标注，联调时只替换方法体，不改变 `main.py` 调用结构。

## 6. 预约服务主图参考模板

`src/modules/1.html` 使用 800×800 直角画布，按预约服务主图参考样式排版：底色 `#effafe`，顶部为蓝色盾牌及「品质优选 医疗服务」标签，中间展示深蓝色药名和独立规格，左侧纵排「医疗机构、专业医生、正品保障、预约留药」，右侧为商品图和椭圆展台。底部使用蓝色横栏和渐变曲线，展示「预约后1小时内 / 联系您提供服务」及在线回复时间。

保留 Jinja 的 `drug_name`、`spec`、`drug_img` 和既有文案变量；未独立传入 `spec` 时，继续从药名末尾的空格分隔内容取规格。展台默认显示，素材已包含展台时可传 `pedestal=false` 关闭。模板不依赖在线字体或装饰图片。此文件为独立参考模板，`poster.py` 的默认生成入口仍读取 `poster_template.html`。
