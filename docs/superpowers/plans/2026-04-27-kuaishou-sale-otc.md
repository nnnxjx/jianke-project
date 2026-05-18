# Kuaishou Sale OTC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add OTC-specific branching to `kuaishou_sale` so OTC products follow the required main-image, title, attribute, and image-upload behavior while RX keeps the current flow.

**Architecture:** Keep `src/kuaishou_sale/main_selenium.py` as the only production file changed and add small helper methods around the existing straight-line flow. Detect the target result row before clicking `新建商品`, dispatch OTC vs RX behavior inside `detail()`, and keep SKU/pricing/submission shared.

**Tech Stack:** Python, Selenium, pandas, unittest, pytest

---

## File Map

- Modify: `src/kuaishou_sale/main_selenium.py`
  - Add target-row detection and OTC/RX flow classification.
  - Add OTC first-page logic for recommended main images and title fill.
  - Add OTC product-info helpers for storage, validity, qualification uploads, and detail-image upload.
- Modify: `test_kuaishou_sale_selenium.py`
  - Add behavior-level unit tests for OTC helper methods and OTC dispatch in `detail()`.
- Modify: `tests/test_kuaishou_sale_selenium.py`
  - Add source-level regression checks for new OTC anchors and helper usage if needed.

### Task 1: Lock Target Row Selection Rules

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing test**

```python
def test_find_target_result_row_prefers_first_row_with_approval_number(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    row1 = MagicMock()
    row2 = MagicMock()
    cell1 = MagicMock(text="修正 风寒感冒颗粒 国药准字A")
    cell2 = MagicMock(text="修正 另一规格 国药准字A")
    row1.find_elements.return_value = [cell1]
    row2.find_elements.return_value = [cell2]
    ks.browser = MagicMock()
    ks.browser.find_elements.return_value = [row1, row2]

    result = ks.find_target_result_row("国药准字A")

    assert result is row1


def test_target_result_row_missing_sets_product_mismatch_error(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.error_message = ""
    ks.driver = MagicMock()
    ks.browser = MagicMock()
    ks.driver.doesWebElementExist.return_value = False
    ks.try_click = MagicMock(return_value=True)
    ks.safe_type = MagicMock(return_value=True)
    ks.wait_after_ui_action = MagicMock()
    ks.find_target_result_row = MagicMock(return_value=None)

    result = ks.shelve(pd.Series({}), "1001", "10", "品牌", "1盒装", "国药准字A")

    assert result is False
    assert "商品信息匹配不上" in ks.error_message
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test_kuaishou_sale_selenium.py -k target_result_row -v`
Expected: FAIL because `find_target_result_row` does not exist yet.

- [ ] **Step 3: Write minimal implementation**

```python
def find_target_result_row(self, approval_number):
    rows = self.browser.find_elements(
        By.XPATH,
        '//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr',
    )
    for row in rows:
        first_cell = row.find_elements(By.XPATH, './td[1]')
        if first_cell and approval_number in (first_cell[0].text or ''):
            return row
    return None
```

Also update `shelve(...)` in the same task so that when `find_target_result_row(...)` returns `None`, it sets the existing product-mismatch error and returns `False`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest test_kuaishou_sale_selenium.py -k target_result_row -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "test: cover kuaishou otc result row matching"
```

### Task 2: Add Flow-Type Detection Before Opening Detail Page

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_detect_flow_type_from_result_row_marks_otc(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    row = MagicMock()
    category_cell = MagicMock(text="医药>OTC(非处方药)>感冒咳嗽用药")
    row.find_elements.return_value = [category_cell]

    assert ks.detect_flow_type_from_result_row(row) == "otc"


def test_detect_flow_type_from_result_row_defaults_to_rx(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    row = MagicMock()
    category_cell = MagicMock(text="医药>处方药")
    row.find_elements.return_value = [category_cell]

    assert ks.detect_flow_type_from_result_row(row) == "rx"


def test_detect_flow_type_from_result_row_fails_when_category_missing(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    row = MagicMock()
    row.find_elements.return_value = []
    ks.error_message = ""

    assert ks.detect_flow_type_from_result_row(row) is None
    assert "类目名称" in ks.error_message
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k flow_type -v`
Expected: FAIL because `detect_flow_type_from_result_row` is missing.

- [ ] **Step 3: Implement flow detection and `shelve()` integration**

```python
def detect_flow_type_from_result_row(self, row):
    category_cells = row.find_elements(By.XPATH, './td[2]')
    if not category_cells:
        self.error_message = '上传失败,无法识别类目名称'
        return None
    category_text = category_cells[0].text
    return 'otc' if 'OTC(非处方药)' in category_text else 'rx'
```

Update `shelve(...)` to:

- find the target row once
- validate its first-column text contains `approval_number`
- derive `flow_type`
- click that row's `新建商品`
- pass `flow_type` into `detail(row, product_id, price, flow_type)`

- [ ] **Step 4: Run the focused tests**

Run: `pytest test_kuaishou_sale_selenium.py -k "flow_type or target_result_row" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: detect kuaishou otc flow from matched row"
```

### Task 3: Add OTC First-Page Main Image And Title Flow

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_click_otc_recommended_main_images_clicks_each_thumbnail(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_after_ui_action = MagicMock()
    ks.get_default_image_count = MagicMock(side_effect=[0, 3])
    thumb1 = MagicMock()
    thumb2 = MagicMock()
    ks.browser = MagicMock()
    ks.browser.find_elements.return_value = [thumb1, thumb2]

    assert ks.click_otc_recommended_main_images()
    assert ks.wait_after_ui_action.call_count == 2


def test_click_otc_recommended_main_images_fails_when_state_unchanged(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_after_ui_action = MagicMock()
    ks.error_message = ""
    thumb = MagicMock()
    ks.browser = MagicMock()
    ks.browser.find_elements.return_value = [thumb]
    ks.get_main_image_state = MagicMock(side_effect=[("img-a",), ("img-a",)])

    assert ks.click_otc_recommended_main_images() is False
    assert "主图" in ks.error_message


def test_fill_otc_title_uses_goods_spec_only_when_prefix_exists(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_for_element = MagicMock(return_value=object())
    ks.clear_input = MagicMock(return_value=True)
    ks.safe_type = MagicMock(return_value=True)

    result = ks.fill_otc_title(pd.Series({"商品规格": "8g*12袋/盒"}))

    assert result is True
    ks.safe_type.assert_called_once()
    assert ks.safe_type.call_args[0][1] == "8g*12袋/盒"


def test_fill_otc_title_uses_brand_common_name_and_specification_without_prefix(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_for_element = MagicMock(return_value=None)
    ks.clear_input = MagicMock(return_value=True)
    ks.safe_type = MagicMock(return_value=True)

    result = ks.fill_otc_title(
        pd.Series({"品牌": "品牌A", "通用名": "通用名A", "商品规格": "8g*12袋/盒"})
    )

    assert result is True
    assert ks.safe_type.call_args[0][1] == "品牌A 通用名A 8g*12袋/盒"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k "recommended_main_images or fill_otc_title" -v`
Expected: FAIL because the OTC helpers do not exist.

- [ ] **Step 3: Implement the minimal OTC first-page helpers**

Implementation notes:

- capture pre-click main-image state before clicking thumbnails
- click all `标品主图推荐` thumbnails in order
- call `wait_after_ui_action()` after each click
- confirm the resulting main-image area is non-empty and changed from the pre-click state when a pre-click state existed
- detect whether the `商品标题` control contains a fixed standard prefix block before building the title text
- when the fixed prefix exists, clear the OTC title suffix field and type `str(row["商品规格"]).strip()`
- when the fixed prefix does not exist, type `品牌 + 通用名 + 商品规格` from Excel fields
- fail if `商品规格` is empty or `nan`, or if `品牌` / `通用名` is missing in the no-prefix layout

- [ ] **Step 4: Run the focused tests**

Run: `pytest test_kuaishou_sale_selenium.py -k "recommended_main_images or fill_otc_title" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: handle kuaishou otc main image and title flow"
```

### Task 4: Dispatch RX vs OTC Behavior Inside `detail()`

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_detail_uses_otc_first_page_flow_for_otc(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.browser = MagicMock()
    ks.driver = MagicMock()
    ks.driver.doesWebElementExist.return_value = False
    ks.close_modal = MagicMock()
    ks.wait_after_ui_action = MagicMock()
    ks.handle_otc_first_page = MagicMock(return_value=True)
    ks.continue_to_product_info = MagicMock(return_value=True)
    ks.fill_otc_required_attributes = MagicMock(return_value=True)
    ks.price_item = MagicMock(return_value=True)
    ks.submit_for_review = MagicMock(return_value=True)

    assert ks.detail(pd.Series({}), "1001", "10", "otc") is True
    ks.handle_otc_first_page.assert_called_once()


def test_detail_keeps_rx_upload_image_check_for_rx(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.browser = MagicMock()
    ks.driver = MagicMock()
    ks.driver.doesWebElementExist.return_value = False
    ks.close_modal = MagicMock()
    ks.wait_after_ui_action = MagicMock()
    ks.upload_imgs = MagicMock(return_value=True)
    ks.continue_to_product_info = MagicMock(return_value=True)
    ks.fill_required_attributes = MagicMock(return_value=True)
    ks.price_item = MagicMock(return_value=True)
    ks.submit_for_review = MagicMock(return_value=True)

    assert ks.detail(pd.Series({}), "1001", "10", "rx") is True
    ks.upload_imgs.assert_called_once()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k "detail_uses_otc or detail_keeps_rx" -v`
Expected: FAIL because `detail()` still has the old signature and no OTC dispatch.

- [ ] **Step 3: Update `detail()` with minimal branching**

Implementation notes:

- change signature to `detail(self, row, product_id, price, flow_type="rx")`
- keep existing shared page init and page-level error checks
- `rx`: keep `upload_imgs()` then `continue_to_product_info()` then `fill_required_attributes()`
- `otc`: run `handle_otc_first_page(row)` then `continue_to_product_info()` then `fill_otc_required_attributes(product_id)`
- keep `price_item(...)`, `submit_for_review()`, and final required-field checks shared

- [ ] **Step 4: Run the focused tests**

Run: `pytest test_kuaishou_sale_selenium.py -k "detail_uses_otc or detail_keeps_rx" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "refactor: branch kuaishou detail flow for otc"
```

### Task 5: Add OTC Product-Info Attribute Handling

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_fill_otc_required_attributes_uses_otc_storage_and_shared_shelf_life(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.get_select_value_by_label = MagicMock(return_value="")
    ks.try_click = MagicMock(return_value=True)
    ks.wait_for_element = MagicMock(return_value=object())
    ks.read_text = MagicMock(return_value="36")

    assert ks.fill_otc_required_attributes("1001") is True
    ks.try_click.assert_any_call(
        '//div[contains(@class,"kwaishop-goods-nexus-pc-select-item-option") and @title="常温(室温)保存（指0℃～30℃）"]'
    )


def test_fill_otc_required_attributes_fills_validity_when_empty(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.get_select_value_by_label = MagicMock(return_value="已有值")
    ks.try_click = MagicMock(return_value=True)
    ks.read_text = MagicMock(return_value="")
    ks.safe_type = MagicMock(return_value=True)

    assert ks.fill_otc_required_attributes("1001") is True
    ks.safe_type.assert_called()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k "fill_otc_required_attributes" -v`
Expected: FAIL because OTC attribute handling does not exist.

- [ ] **Step 3: Implement minimal OTC attribute handling**

Implementation notes:

- preserve the current shared `剩余有效期=超过6个月` click
- use the OTC storage option title `常温(室温)保存（指0℃～30℃）`
- read the `有效期` field first
- write `36` only when empty and writable
- treat prefilled read-only `36` as success
- do not wire image uploads into this step yet; keep this task focused on field values only

- [ ] **Step 4: Run the focused tests**

Run: `pytest test_kuaishou_sale_selenium.py -k "fill_otc_required_attributes" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: support kuaishou otc required attributes"
```

### Task 6: Add Product First-Image Retrieval

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
@patch("src.kuaishou_sale.main_selenium.base.downloadImgByUrl")
@patch("src.kuaishou_sale.main_selenium.base.getItemImages")
@patch("src.kuaishou_sale.main_selenium.service.getProduct")
def test_get_product_first_image_downloads_unique_local_file(
    self, get_product_mock, get_item_images_mock, download_mock
):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    get_product_mock.return_value = {"images": [{"imageUrl": "https://img/a.jpg"}]}
    get_item_images_mock.return_value = ["https://img/a.jpg"]
    download_mock.return_value = "D:/workspace/mis/py-rpa/images/1001_otc.jpg"

    result = ks.get_product_first_image("1001")

    assert result.endswith("1001_otc.jpg")


@patch("src.kuaishou_sale.main_selenium.base.getItemImages")
@patch("src.kuaishou_sale.main_selenium.service.getProduct")
def test_get_product_first_image_fails_when_no_usable_images(
    self, get_product_mock, get_item_images_mock
):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.error_message = ""
    get_product_mock.return_value = {"images": []}
    get_item_images_mock.return_value = []

    result = ks.get_product_first_image("1001")

    assert result is False
    assert "首图" in ks.error_message
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k get_product_first_image -v`
Expected: FAIL because `get_product_first_image` does not exist.

- [ ] **Step 3: Implement minimal image-source helper**

Implementation notes:

- call `service.getProduct(product_id)`
- derive URLs with `base.getItemImages(images)`
- fail if the resulting list is empty
- set a clear first-image error if `service.getProduct(...)`, `images`, or `base.getItemImages(...)` yields no usable image
- download only the first image using a product-scoped filename such as `f"{product_id}_otc.jpg"`

- [ ] **Step 4: Run the focused tests**

Run: `pytest test_kuaishou_sale_selenium.py -k get_product_first_image -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: add kuaishou otc first-image retrieval"
```

### Task 7: Add Field-Scoped Qualification Upload Helper

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_upload_single_image_field_reports_field_specific_failure(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_for_element = MagicMock(return_value=None)
    ks.error_message = ""

    assert ks.upload_single_image_field("产品说明书", "D:/a.jpg") is False
    assert "产品说明书" in ks.error_message


def test_upload_single_image_field_succeeds_when_preview_appears(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_for_element = MagicMock(return_value=object())
    ks.browser = MagicMock()

    assert ks.upload_single_image_field("产品说明书", "D:/a.jpg") is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test_kuaishou_sale_selenium.py -k upload_single_image_field -v`
Expected: FAIL because `upload_single_image_field` does not exist.

- [ ] **Step 3: Implement the minimal field-scoped upload helper**

Implementation notes:

- use one helper for `产品说明书` and `药品注册证书`
- scope locators by the field label text
- choose local upload from the popover when present
- send the local path to the upload input in that field
- verify a preview image appears in that field
- set a field-specific error if any step fails

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest test_kuaishou_sale_selenium.py -k upload_single_image_field -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: add kuaishou otc qualification upload helper"
```

### Task 8: Add OTC Detail-Image Upload Helper

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing test**

```python
def test_upload_otc_detail_image_succeeds_when_single_preview_appears(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.wait_for_element = MagicMock(return_value=object())
    ks.browser = MagicMock()
    ks.browser.find_elements.side_effect = [[], [MagicMock()]]

    assert ks.upload_otc_detail_image("D:/a.jpg") is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test_kuaishou_sale_selenium.py -k upload_otc_detail_image -v`
Expected: FAIL because `upload_otc_detail_image` does not exist or is incomplete.

- [ ] **Step 3: Implement the minimal detail-image uploader**

Implementation notes:

- locate the `商品详情图` uploader by label-scoped container
- send the local path once
- wait until the uploaded detail preview count becomes `1`
- set a field-specific error if the preview never appears

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest test_kuaishou_sale_selenium.py -k upload_otc_detail_image -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: add kuaishou otc detail image upload"
```

### Task 9: Wire OTC Image Uploads Into Product-Info Flow

**Files:**
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing test**

```python
def test_fill_otc_required_attributes_uploads_all_otc_images(self):
    ks = KuaishouSaleSelenium.__new__(KuaishouSaleSelenium)
    ks.get_select_value_by_label = MagicMock(return_value="已有值")
    ks.try_click = MagicMock(return_value=True)
    ks.read_text = MagicMock(return_value="36")
    ks.get_product_first_image = MagicMock(return_value="D:/1001_otc.jpg")
    ks.upload_single_image_field = MagicMock(return_value=True)
    ks.upload_otc_detail_image = MagicMock(return_value=True)

    assert ks.fill_otc_required_attributes("1001") is True
    ks.upload_single_image_field.assert_any_call("产品说明书", "D:/1001_otc.jpg")
    ks.upload_single_image_field.assert_any_call("药品注册证书", "D:/1001_otc.jpg")
    ks.upload_otc_detail_image.assert_called_once_with("D:/1001_otc.jpg")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test_kuaishou_sale_selenium.py -k uploads_all_otc_images -v`
Expected: FAIL because `fill_otc_required_attributes` does not yet orchestrate all three uploads.

- [ ] **Step 3: Wire the helpers into `fill_otc_required_attributes(product_id)`**

Implementation notes:

- after storage and validity checks, call `get_product_first_image(product_id)` once
- use that same local path for `upload_single_image_field("产品说明书", image_path)`
- use that same local path for `upload_single_image_field("药品注册证书", image_path)`
- then call `upload_otc_detail_image(image_path)`
- stop on first failure and preserve the field-specific error message

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest test_kuaishou_sale_selenium.py -k uploads_all_otc_images -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "feat: wire kuaishou otc image uploads into product info flow"
```

### Task 10: Refresh Source-Level Regression Checks

**Files:**
- Modify: `tests/test_kuaishou_sale_selenium.py`
- Modify: `src/kuaishou_sale/main_selenium.py`

- [ ] **Step 1: Write the failing assertions**

```python
def test_kuaishou_selenium_contains_otc_flow_hooks() -> None:
    text = read_main_selenium_text()

    assert "OTC(非处方药)" in text
    assert "常温(室温)保存（指0℃～30℃）" in text
    assert "产品说明书" in text
    assert "药品注册证书" in text
    assert "商品详情图" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_kuaishou_sale_selenium.py -v`
Expected: FAIL until OTC hooks land in the source.

- [ ] **Step 3: Keep the source assertions minimal**

Only add assertions that guard the new OTC-specific anchors and avoid overfitting the exact implementation structure.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_kuaishou_sale_selenium.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_kuaishou_sale_selenium.py src/kuaishou_sale/main_selenium.py
git commit -m "test: add source checks for kuaishou otc flow"
```

### Task 11: Run Full Kuaishou Verification

**Files:**
- Modify: `src/kuaishou_sale/main_selenium.py`
- Modify: `test_kuaishou_sale_selenium.py`
- Modify: `tests/test_kuaishou_sale_selenium.py`

- [ ] **Step 1: Run focused unit suite**

Run: `pytest test_kuaishou_sale_selenium.py -v`
Expected: PASS.

- [ ] **Step 2: Run source-level regression suite**

Run: `pytest tests/test_kuaishou_sale_selenium.py -v`
Expected: PASS.

- [ ] **Step 3: Run both suites together**

Run: `pytest test_kuaishou_sale_selenium.py tests/test_kuaishou_sale_selenium.py -v`
Expected: PASS with no OTC or RX regressions.

- [ ] **Step 4: Review changed production flow for YAGNI**

Check that:

- RX still uses the existing `upload_imgs()` path
- OTC-only strings and locators are not referenced from the RX branch
- image downloads use a product-scoped filename

- [ ] **Step 5: Commit final verified state**

```bash
git add src/kuaishou_sale/main_selenium.py test_kuaishou_sale_selenium.py tests/test_kuaishou_sale_selenium.py
git commit -m "feat: add kuaishou otc product creation flow"
```
