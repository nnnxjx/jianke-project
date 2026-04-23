# PDD Sale AB Category Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add support for the new Pinduoduo AB-tested category page while preserving the existing legacy OTC and RX publish flow.

**Architecture:** Keep `src/pdd_sale/main.py` as the integration point, add a small page-mode detection layer, and split category entry from downstream OTC / RX handling. Preserve legacy `container_v` and category-tab setup, preserve existing SKU / submit logic, and cover the new deterministic behavior with focused unit tests.

**Tech Stack:** Python, pytest, Selenium-based page automation, `apply_patch` edits

---

## File Map

- Modify: `src/pdd_sale/main.py`
  - Add category page mode detection helpers.
  - Preserve legacy category-page initialization.
  - Split legacy OTC / RX entry from new AB-page entry.
  - Reuse existing downstream SKU, shipping, and submit flow.
- Modify: `tests/test_pdd_sale_build_config.py`
  - Keep existing packaging assertions.
  - Add AST/text-level regression tests for new helper methods and routing hooks in `main.py`.

## Task 1: Add Failing Tests For Page Mode Detection

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add AST/text-level tests that assert `src/pdd_sale/main.py` contains a dedicated category page mode detector and the required detection behavior from the spec.

```python
def test_pdd_sale_main_defines_category_page_mode_detector() -> None:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert "detect_category_page_mode" in method_names


def test_pdd_sale_main_recognizes_ab_category_page_markers() -> None:
    text = read_main_text()

    assert 'goodsCarouselId' in text
    assert 'goodsNameId' in text
    assert '发布新商品' in text


def test_pdd_sale_main_detection_supports_bounded_recheck_and_layout_error() -> None:
    text = read_main_text()

    assert '当前商品分类页面布局不支持' in text
    assert 'detect_category_page_mode' in text


def test_pdd_sale_main_detection_supports_legacy_layout_marker() -> None:
    text = read_main_text()

    assert '//div[@class="cate-container"]' in text


def test_pdd_sale_main_detection_checks_ab_markers_before_legacy_marker() -> None:
    text = read_main_text()

    detector_start = text.index('def detect_category_page_mode')
    detector_end = text.index('def process_single_product')
    detector_text = text[detector_start:detector_end]

    assert detector_text.index('goodsCarouselId') < detector_text.index('//div[@class="cate-container"]')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "category_page_mode_detector or ab_category_page_markers or bounded_recheck_and_layout_error or legacy_layout_marker or checks_ab_markers_before_legacy_marker" -v`
Expected: FAIL because `main.py` does not yet define the detector or AB marker logic.

- [ ] **Step 3: Write minimal implementation**

Add a new helper in `src/pdd_sale/main.py` with a shape like:

```python
def detect_category_page_mode(self):
    for _ in range(2):
        if self.driver.doesWebElementExist('//*[@id="goodsCarouselId"]'):
            return "ab"
        if self.driver.doesWebElementExist('//*[contains(text(), "发布新商品")]'):
            return "ab"
        if self.driver.doesWebElementExist('//div[@class="cate-container"]'):
            return "legacy"
        time.sleep(1)
    return None
```

Do not finish the full behavior in this step beyond what is needed to support the test.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "category_page_mode_detector or ab_category_page_markers or bounded_recheck_and_layout_error or legacy_layout_marker or checks_ab_markers_before_legacy_marker" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/main.py
git commit -m "feat: add pdd category page mode detection"
```

## Task 2: Add Failing Tests For Process Routing And New Error Paths

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests asserting `process_single_product()` no longer hard-waits only on `cate-container`, now calls the page-mode detector, and defines the new user-facing error paths.

```python
def test_pdd_sale_main_process_single_product_uses_page_mode_detection() -> None:
    text = read_main_text()

    assert 'detect_category_page_mode(' in text


def test_pdd_sale_main_process_single_product_supports_ab_category_flow() -> None:
    text = read_main_text()

    assert 'handle_ab_otc_category' in text
    assert 'handle_ab_rx_category' in text


def test_pdd_sale_main_defines_new_ab_error_messages() -> None:
    text = read_main_text()

    assert '当前商品分类页面布局不支持' in text
    assert 'AB分类页未完成推荐分类或标品区域加载' in text
    assert 'AB分类页点击下一步后未进入商品编辑页' in text


def test_pdd_sale_main_process_single_product_no_longer_requires_only_cate_container() -> None:
    text = read_main_text()

    assert 'detect_category_page_mode()' in text
    assert "if page_mode == \"legacy\":" in text
    assert "elif page_mode == \"ab\":" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "page_mode_detection or ab_category_flow or new_ab_error_messages or no_longer_requires_only_cate_container" -v`
Expected: FAIL because the routing and new AB error handling have not yet been added.

- [ ] **Step 3: Write minimal implementation**

Update `process_single_product()` to:

```python
page_mode = self.detect_category_page_mode()
if page_mode == "legacy":
    ...
elif page_mode == "ab":
    ...
else:
    self.error_message = "当前商品分类页面布局不支持"
    return False
```

Add dispatch targets for:

- `handle_ab_otc_category`
- `handle_ab_rx_category`

Do not remove SKU / inventory, shipping, or submit flow after the dispatch block.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "page_mode_detection or ab_category_flow or new_ab_error_messages or no_longer_requires_only_cate_container" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/main.py
git commit -m "feat: route pdd category flow by page mode"
```

## Task 3: Add Failing Tests For Legacy Initialization Preservation

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that verify the refactor keeps a dedicated legacy initialization path and still references both `beast-core-tab-top` and `cate_tree_tab` before legacy OTC locator usage.

```python
def test_pdd_sale_main_defines_legacy_category_initialization_helper() -> None:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'initialize_legacy_category_page' in method_names


def test_pdd_sale_main_legacy_initialization_helper_preserves_category_tab_setup() -> None:
    text = read_main_text()

    assert 'beast-core-tab-top' in text
    assert 'cate_tree_tab' in text


def test_pdd_sale_main_keeps_container_v_aware_otc_search() -> None:
    text = read_main_text()

    assert 'category-search-standard-{self.container_v}' in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "legacy_category_initialization_helper or category_tab_setup or container_v_aware_otc_search" -v`
Expected: FAIL because the dedicated legacy initialization helper does not yet exist.

- [ ] **Step 3: Write minimal implementation**

Keep or extract legacy initialization into a helper in `src/pdd_sale/main.py`, for example:

```python
def initialize_legacy_category_page(self):
    if self.driver.doesWebElementExist('//div[@data-testid="beast-core-tab-top"]'):
        self.container_v = "v3"
        self.driver.find_element('//div[@data-tracking-click-viewid="cate_tree_tab"]').click()
        base.wait_random_time(1, 3)
```

Ensure legacy OTC code still uses:

```python
f'//div[@class="category-search-standard-{self.container_v}"]//div[@data-testid="beast-core-input"]//input'
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "legacy_category_initialization_helper or category_tab_setup or container_v_aware_otc_search" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/main.py
git commit -m "refactor: preserve legacy pdd category initialization"
```

## Task 4: Add Failing Tests For AB Pre-Step Hooks

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that assert the new AB path has explicit helpers for uploading images and waiting for recommendation readiness, but not yet the final next-step transition.

```python
def test_pdd_sale_main_defines_ab_category_prestep_helper() -> None:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'prepare_ab_category_page' in method_names


def test_pdd_sale_main_ab_flow_waits_for_recommendation_readiness() -> None:
    text = read_main_text()

    assert 'selectedCateId' in text or 'catePredictList' in text
    assert 'standardPropertyId' in text
    assert 'AB分类页未完成推荐分类或标品区域加载' in text


def test_pdd_sale_main_ab_readiness_checks_cover_container_item_and_selected_state() -> None:
    text = read_main_text()

    assert 'selectedCateId' in text
    assert 'catePredictList' in text or 'chooseCategory' in text
    assert 'standardPropertyId' in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_category_prestep_helper or waits_for_recommendation_readiness or ab_readiness_checks_cover_container_item_and_selected_state" -v`
Expected: FAIL because the AB pre-step helpers do not exist yet.

- [ ] **Step 3: Write minimal implementation**

Add helpers in `src/pdd_sale/main.py` such as:

```python
def prepare_ab_category_page(self, df, productData):
    if not self.upload_ab_category_images(productData):
        return False
    if not self.safe_type('//*[@id="goodsNameId"]//input', df["标题后缀"]):
        return False
    return self.wait_for_ab_category_ready()
```

And supporting helpers that:

- preserve `self.firstimage`
- wait for selected recommendation readiness
- wait for standard-product block

Do not put the standard-product search or `下一步, 完善商品信息` transition into this helper; those belong to the OTC / RX AB handlers after search.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_category_prestep_helper or waits_for_recommendation_readiness or ab_readiness_checks_cover_container_item_and_selected_state" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/main.py
git commit -m "feat: add pdd ab category page pre-step"
```

## Task 5: Add Failing Tests For AB OTC / RX Handlers

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests asserting the AB flow has dedicated OTC and RX handlers and that RX still protects title completion before `fill_rx_basic_info(df)`.

```python
def test_pdd_sale_main_defines_ab_otc_and_rx_handlers() -> None:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'handle_ab_otc_category' in method_names
    assert 'handle_ab_rx_category' in method_names


def test_pdd_sale_main_rx_path_still_writes_title_before_rx_basic_info() -> None:
    text = read_main_text()

    assert 'fill_rx_basic_info(df)' in text
    assert '//div[@class="title-label"]//input' in text


def test_pdd_sale_main_ab_flow_uses_next_step_transition() -> None:
    text = read_main_text()

    assert '下一步, 完善商品信息' in text
    assert 'AB分类页点击下一步后未进入商品编辑页' in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_otc_and_rx_handlers or rx_path_still_writes_title or ab_flow_uses_next_step_transition" -v`
Expected: FAIL because the AB handlers do not exist yet.

- [ ] **Step 3: Write minimal implementation**

Implement:

- `handle_ab_otc_category(self, df, productData)`
- `handle_ab_rx_category(self, df, productData)`

These handlers should:

1. call the shared AB pre-step
2. run product-type-specific standard-product search using AB-page locators
3. transition into the goods form
4. call existing OTC / RX form-fill behavior
5. ensure RX final title is written if needed before `fill_rx_basic_info(df)`

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_otc_and_rx_handlers or rx_path_still_writes_title or ab_flow_uses_next_step_transition" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/main.py
git commit -m "feat: add pdd ab otc and rx handlers"
```

## Task 6: Verify Full Targeted Test Suite

**Files:**
- Modify: `src/pdd_sale/main.py`
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Run the full target test file**

Run: `pytest tests/test_pdd_sale_build_config.py -v`
Expected: PASS for both old packaging assertions and new category-flow assertions.

- [ ] **Step 2: Fix any failing assertions with minimal implementation**

If any test fails, make the smallest change necessary in `src/pdd_sale/main.py` or `tests/test_pdd_sale_build_config.py`.

- [ ] **Step 3: Re-run the full target test file**

Run: `pytest tests/test_pdd_sale_build_config.py -v`
Expected: PASS

- [ ] **Step 4: Review the final diff**

Run: `git diff -- src/pdd_sale/main.py tests/test_pdd_sale_build_config.py docs/superpowers/specs/2026-04-22-pdd-sale-ab-category-design.md docs/superpowers/plans/2026-04-22-pdd-sale-ab-category.md`
Expected: Diff only contains the AB compatibility change, tests, and planning docs.

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/main.py tests/test_pdd_sale_build_config.py docs/superpowers/specs/2026-04-22-pdd-sale-ab-category-design.md docs/superpowers/plans/2026-04-22-pdd-sale-ab-category.md
git commit -m "feat: support pdd ab category publish flow"
```
