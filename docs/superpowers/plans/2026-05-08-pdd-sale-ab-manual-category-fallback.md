# PDD Sale AB Manual Category Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Update the PDD AB category flow so it accepts no-recommendation states, falls back to manual category selection when needed, and keeps downstream OTC and RX behavior unchanged.

**Architecture:** Keep `src/pdd_sale/base_flow.py` as the single integration point for AB category preparation. Redefine `wait_for_ab_category_ready()` as a readiness gate instead of a recommendation gate, then add a small set of AB-only helpers that infer the expected first-level category from Excel, inspect the selected recommendation, and drive the manual category modal when recommendation is missing or mismatched.

**Tech Stack:** Python, pytest, Selenium-based browser automation, `apply_patch` edits

---

## File Map

- Modify: `src/pdd_sale/base_flow.py`
  - Relax the AB readiness wait so it accepts both recommendation and no-recommendation page states.
  - Add helpers for expected first-level category inference, recommendation text inspection, manual-fallback decision, and AB manual modal automation.
  - Keep `handle_ab_rx_category(...)`, `handle_ab_otc_category(...)`, and downstream goods-form logic unchanged except for the shared AB preparation hook.
- Modify: `tests/test_pdd_sale_build_config.py`
  - Add text- and AST-level regression tests that pin the new AB readiness selectors, fallback helpers, and manual category entry hooks in `base_flow.py`.

## Task 1: Add Failing Tests For AB Readiness Broadening

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that assert `src/pdd_sale/base_flow.py` now treats AB readiness as either recommendation-present or no-recommendation-manual-entry state.

```python
def test_pdd_base_flow_ab_ready_wait_still_checks_selected_category_panel() -> None:
    text = read_pdd_base_flow_text()

    assert '//*[@id="selectedCateId"]' in text
    assert '//*[@id="standardPropertyId"]' in text


def test_pdd_base_flow_ab_ready_wait_supports_no_recommendation_block() -> None:
    text = read_pdd_base_flow_text()

    assert '暂无推荐的分类' in text
    assert 'choose_cate_new' in text


def test_pdd_base_flow_ab_ready_wait_no_longer_requires_checked_recommendation() -> None:
    text = read_pdd_base_flow_text()

    wait_start = text.index('def wait_for_ab_category_ready')
    wait_end = text.index('def upload_ab_category_images')
    wait_text = text[wait_start:wait_end]

    assert 'has_selected_item' not in wait_text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_ready_wait_still_checks_selected_category_panel or ab_ready_wait_supports_no_recommendation_block or ab_ready_wait_no_longer_requires_checked_recommendation" -v`
Expected: FAIL because the current wait still requires a selected recommendation and does not reference the no-recommendation block.

- [ ] **Step 3: Write minimal implementation**

Update `wait_for_ab_category_ready()` in `src/pdd_sale/base_flow.py` so its core logic looks like:

```python
def wait_for_ab_category_ready(self, timeout=20):
    for _ in range(timeout):
        has_category_panel = ...
        has_standard_panel = ...
        recommendation_items = ...
        has_no_recommendation_entry = self.driver.doesWebElementExist(
            '//*[@id="selectedCateId"]//*[contains(.,"暂无推荐的分类")]'
        ) or self.driver.doesWebElementExist(
            '//*[@id="selectedCateId"]//button[@data-tracking-viewid="choose_cate_new"]'
        )

        if has_category_panel and has_standard_panel and (
            recommendation_items or has_no_recommendation_entry
        ):
            return True
        time.sleep(1)
```

Preserve the existing timeout shape and keep the AB readiness error message explicit.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "ab_ready_wait_still_checks_selected_category_panel or ab_ready_wait_supports_no_recommendation_block or ab_ready_wait_no_longer_requires_checked_recommendation" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "fix: broaden pdd ab category readiness"
```

## Task 2: Add Failing Tests For Recommendation Decision Helpers

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that pin helper methods for first-level category expectation and recommendation mismatch detection.

```python
def test_pdd_base_flow_defines_ab_expected_first_category_helper() -> None:
    tree = ast.parse(read_pdd_base_flow_text(), filename=str(PDD_BASE_FLOW_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'get_expected_ab_first_category' in method_names


def test_pdd_base_flow_expected_first_category_helper_supports_rx_and_otc() -> None:
    text = read_pdd_base_flow_text()

    assert 'if "处方药" in str(first_catalog):' in text
    assert 'return "处方药"' in text
    assert 'return "OTC药品"' in text


def test_pdd_base_flow_defines_recommendation_text_and_fallback_helpers() -> None:
    tree = ast.parse(read_pdd_base_flow_text(), filename=str(PDD_BASE_FLOW_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'get_selected_ab_recommendation_text' in method_names
    assert 'should_use_manual_ab_category_selection' in method_names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "expected_first_category_helper or fallback_helpers" -v`
Expected: FAIL because the helpers do not exist yet.

- [ ] **Step 3: Write minimal implementation**

Add helpers in `src/pdd_sale/base_flow.py` with behavior like:

```python
def get_expected_ab_first_category(self, first_catalog):
    if "处方药" in str(first_catalog):
        return "处方药"
    return "OTC药品"


def get_selected_ab_recommendation_text(self):
    ...


def should_use_manual_ab_category_selection(self, first_catalog):
    expected = self.get_expected_ab_first_category(first_catalog)
    selected_text = self.get_selected_ab_recommendation_text()
    ...
```

The manual-selection decision should return `True` when there is no selected recommendation or when the selected recommendation first-level category does not match the expected category.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "expected_first_category_helper or fallback_helpers" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "feat: add pdd ab recommendation fallback helpers"
```

## Task 3: Add Failing Tests For Manual Category Modal Automation Hooks

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that require a dedicated AB manual category helper and pin the two manual-entry button variants plus modal confirmation selector.

```python
def test_pdd_base_flow_defines_manual_ab_category_helper() -> None:
    tree = ast.parse(read_pdd_base_flow_text(), filename=str(PDD_BASE_FLOW_FILE))
    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    assert 'select_ab_category_manually' in method_names


def test_pdd_base_flow_manual_ab_helper_supports_both_entry_buttons() -> None:
    text = read_pdd_base_flow_text()

    assert 'choose_cate_new' in text
    assert 'manually_select_product_category' in text


def test_pdd_base_flow_manual_ab_helper_confirms_modal_selection() -> None:
    text = read_pdd_base_flow_text()

    assert 'data-testid="beast-core-modal"' in text
    assert 'contains(.,"确认")' in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "manual_ab_category_helper or both_entry_buttons or confirms_modal_selection" -v`
Expected: FAIL because there is no dedicated AB manual selection helper yet.

- [ ] **Step 3: Write minimal implementation**

Add `select_ab_category_manually(first_catalog)` to `src/pdd_sale/base_flow.py`.

The helper should:

```python
def select_ab_category_manually(self, first_catalog):
    expected_first_category = self.get_expected_ab_first_category(first_catalog)
    if not self.safe_click('//*[@id="selectedCateId"]//button[@data-tracking-viewid="choose_cate_new"]'):
        if not self.safe_click('//*[@id="selectedCateId"]//button[@data-tracking-viewid="manually_select_product_category"]'):
            self.error_message = "AB分类页手动选择分类入口不存在"
            return False
    ...
    if not self.safe_click('//div[@data-testid="beast-core-modal"]//button[contains(.,"确认")]'):
        self.error_message = "AB分类页手动选择分类确认失败"
        return False
    return True
```

Use visible text to choose `处方药` or `OTC药品`, then click the first available option in each later column when present.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "manual_ab_category_helper or both_entry_buttons or confirms_modal_selection" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "feat: add pdd ab manual category modal flow"
```

## Task 4: Integrate The Fallback Into Shared AB Preparation

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Modify: `src/pdd_sale/base_flow.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests asserting `prepare_ab_category_page(...)` now performs the shared fallback decision after readiness succeeds.

```python
def test_pdd_base_flow_prepare_ab_category_page_uses_manual_selection_decision() -> None:
    text = read_pdd_base_flow_text()

    prepare_start = text.index('def prepare_ab_category_page')
    prepare_end = text.index('def wait_for_ab_standard_properties_ready')
    prepare_text = text[prepare_start:prepare_end]

    assert 'wait_for_ab_category_ready()' in prepare_text
    assert 'should_use_manual_ab_category_selection' in prepare_text
    assert 'select_ab_category_manually' in prepare_text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "prepare_ab_category_page_uses_manual_selection_decision" -v`
Expected: FAIL because shared AB preparation does not yet perform the fallback.

- [ ] **Step 3: Write minimal implementation**

Update `prepare_ab_category_page(...)` in `src/pdd_sale/base_flow.py` to:

```python
def prepare_ab_category_page(self, df, productData):
    ...
    if not self.wait_for_ab_category_ready():
        return False

    if self.should_use_manual_ab_category_selection(df["一级分类"]):
        if not self.select_ab_category_manually(df["一级分类"]):
            return False

    return True
```

Do not add OTC/RX branching here; keep this as a shared AB step.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "prepare_ab_category_page_uses_manual_selection_decision" -v`
Expected: PASS

- [ ] **Step 5: Run focused regression tests**

Run: `pytest tests/test_pdd_sale_build_config.py -k "pdd_base_flow and (ab_ready_wait or expected_first_category_helper or fallback_helpers or manual_ab_category_helper or prepare_ab_category_page_uses_manual_selection_decision)" -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "fix: fallback to manual category on pdd ab page"
```

## Task 5: Verify Full Targeted Regression Surface

**Files:**
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Run the existing PDD build-config regression tests**

Run: `pytest tests/test_pdd_sale_build_config.py -v`
Expected: PASS

- [ ] **Step 2: Inspect failures and fix only if they are caused by this feature**

If a new assertion fails because the current text anchors are too brittle, adjust the tests or selectors minimally without changing unrelated PDD behavior.

- [ ] **Step 3: Re-run the full target test file**

Run: `pytest tests/test_pdd_sale_build_config.py -v`
Expected: PASS

- [ ] **Step 4: Commit verification-only follow-up if needed**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "test: align pdd ab category fallback coverage"
```

Only do this if Task 4 left any test-only or tiny follow-up fix unstaged.
