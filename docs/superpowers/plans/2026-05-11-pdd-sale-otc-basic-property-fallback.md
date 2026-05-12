# PDD Sale OTC Basic Property Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fill missing OTC basic properties from `getProduct()` and approval-number rules when the PDD goods form fields are empty.

**Architecture:** Keep `src/pdd_sale/base_flow.py` as the only behavior change point. Add small, deterministic helpers for value derivation and field lookup, then plug them into the existing OTC basic-info fill path without changing the surrounding category, SKU, or submit flow.

**Tech Stack:** Python, pytest, Selenium WebDriver, existing `getProduct()` service response, `apply_patch` edits

---

## File Map

- Modify: `src/pdd_sale/base_flow.py`
  - Add helpers for approval-number classification and `massDate` conversion.
  - Extend OTC basic-property fill logic to cover `生产企业`, `有效期`, `使用剂量`, and `药品分类` when empty.
  - Keep the current `药品名称`, `用法`, `剩余保质期`, and `到期日期` behavior intact.
  - Update the OTC call site so it passes `manufacturer`, `massDate`, `dosage`, and Excel `批准文号` into `fill_otc_basic_info()`.
- Modify: `tests/test_pdd_sale_build_config.py`
  - Add source-level regression checks for the new helpers and the new OTC property labels.
  - Add direct unit tests for the deterministic helper methods using `object.__new__(BasePDDSaleFlow)`.

## Task 1: Add Failing Tests For The New Deterministic Helpers

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that pin the new helper methods and the classification rules.

```python
def test_pdd_sale_base_flow_defines_otc_fallback_helpers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "get_otc_effective_period_value_and_unit" in method_names
    assert "get_otc_drug_category_from_approval" in method_names


def test_pdd_sale_base_flow_otc_category_defaults_to_middle_herb_when_unknown() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_drug_category_from_approval("国药准字A123") == "中药"


def test_pdd_sale_base_flow_otc_category_maps_z_h_s() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_drug_category_from_approval("国药准字Z37021269") == "中药"
    assert flow.get_otc_drug_category_from_approval("国药准字H2010XXXX") == "化药"
    assert flow.get_otc_drug_category_from_approval("国药准字S2010XXXX") == "生物制品"


def test_pdd_sale_base_flow_otc_mass_date_under_30_uses_days() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit(30) == (30, "天")


def test_pdd_sale_base_flow_otc_mass_date_over_30_uses_rounded_months() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit(45) == (2, "月")


def test_pdd_sale_base_flow_otc_mass_date_empty_returns_none() -> None:
    from src.pdd_sale.base_flow import BasePDDSaleFlow

    flow = object.__new__(BasePDDSaleFlow)

    assert flow.get_otc_effective_period_value_and_unit("") is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "pdd_sale_base_flow_otc" -v`

Expected: FAIL because the helpers do not exist yet.

- [ ] **Step 3: Write minimal implementation**

Add the smallest helper implementations to `src/pdd_sale/base_flow.py`:

```python
def get_otc_drug_category_from_approval(self, approval_no):
    approval_no = str(approval_no).upper().strip()
    if "Z" in approval_no:
        return "中药"
    if "H" in approval_no:
        return "化药"
    if "S" in approval_no:
        return "生物制品"
    return "中药"


def get_otc_effective_period_value_and_unit(self, mass_date):
    try:
        mass_date = int(float(str(mass_date).strip()))
    except (TypeError, ValueError):
        return None
    if mass_date <= 30:
        return mass_date, "天"
    return max(1, round(mass_date / 30)), "月"
```

If `get_otc_effective_period_value_and_unit(...)` returns `None`, the caller must skip the `有效期` fallback fill.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "otc_fallback_helpers or otc_category_defaults_to_middle_herb_when_unknown or otc_mass_date_under_30_uses_days or otc_mass_date_over_30_uses_rounded_months" -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "feat: add pdd otc fallback helper tests"
```

## Task 2: Add Failing Tests For OTC Property Field Hooks

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add source-level tests that pin the new field labels and the fallback hooks in `fill_otc_basic_info()`.

```python
def test_pdd_sale_base_flow_otc_basic_info_mentions_new_fields() -> None:
    text = read_base_flow_text()

    assert 'find_property_input_by_label("生产企业")' in text
    assert 'find_property_input_by_label("有效期")' in text
    assert 'find_property_input_by_label("使用剂量")' in text
    assert 'find_property_input_by_label("药品分类")' in text


def test_pdd_sale_base_flow_otc_basic_info_uses_product_fallback_fields() -> None:
    text = read_base_flow_text()

    assert 'productData["product"]["manufacturer"]' in text
    assert 'productData["product"]["massDate"]' in text
    assert 'productData["product"]["dosage"]' in text
    assert 'df["批准文号"]' in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "otc_basic_info_mentions_new_fields or otc_basic_info_uses_product_fallback_fields" -v`

Expected: FAIL because the labels and fallback hooks are not present yet.

- [ ] **Step 3: Write minimal implementation**

Update `fill_otc_basic_info()` in `src/pdd_sale/base_flow.py` to look up the four fields and fill them only when empty.

Also update the OTC caller that invokes `fill_otc_basic_info()` so it passes:

1. `productData["product"]["manufacturer"]`
2. `productData["product"]["massDate"]`
3. `productData["product"]["dosage"]`
4. `df["批准文号"]`

Use the existing label-based helpers:

```python
input_element = self.find_property_input_by_label("生产企业")
input_element = self.find_property_input_by_label("有效期")
input_element = self.find_property_input_by_label("使用剂量")
input_element = self.find_property_input_by_label("药品分类")
```

Use the page value check with `get_attribute("value")` and the existing dropdown selection pattern where needed.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "otc_basic_info_mentions_new_fields or otc_basic_info_uses_product_fallback_fields" -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_pdd_sale_build_config.py src/pdd_sale/base_flow.py
git commit -m "feat: wire pdd otc property fallback hooks"
```

## Task 3: Implement The OTC Fallback Fill Behavior

**Files:**
- Modify: `src/pdd_sale/base_flow.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add direct tests for the fill behavior using lightweight stubs for property inputs and `getProduct()`-style values.

Focus on these cases:

1. empty `生产企业` falls back to `manufacturer`
2. empty `有效期` value and empty unit with `massDate <= 30` fills days and selects `天`
3. empty `有效期` value and empty unit with `massDate > 30` fills rounded months and selects `月`
4. empty `使用剂量` falls back to `dosage`
5. empty `药品分类` resolves from `批准文号`, mapping `Z` to `中药`, `H` to `化药`, `S` to `生物制品`, and defaulting to `中药`

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_pdd_sale_build_config.py -k "pdd_sale_base_flow_otc" -v`

Expected: FAIL because the field-fill branches are not implemented yet.

- [ ] **Step 3: Write minimal implementation**

Implement the new branches in `fill_otc_basic_info()`:

```python
# 生产企业
# 1. find the input by label
# 2. if empty, fill with productData["product"]["manufacturer"] only when that source value is present

# 有效期
# 1. only treat the numeric input value as the empty check
# 2. derive value/unit from get_otc_effective_period_value_and_unit(productData["product"]["massDate"])
# 3. if the helper returns None, skip the field

# 使用剂量
# 1. find the input by label
# 2. if empty, fill with productData["product"]["dosage"] only when that source value is present

# 药品分类
# 1. find the select input by label
# 2. click the input, then choose the matching option from the listbox
# 3. if empty, derive from df["批准文号"] using get_otc_drug_category_from_approval()
```

Keep the current `用法`, `剩余保质期`, and `到期日期` code as-is.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_pdd_sale_build_config.py -k "pdd_sale_base_flow_otc" -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/base_flow.py tests/test_pdd_sale_build_config.py
git commit -m "fix: fill pdd otc properties from product data"
```

## Task 4: Run The Relevant Regression Suite

**Files:**
- None

- [ ] **Step 1: Run the focused pdd sale regression tests**

Run: `pytest tests/test_pdd_sale_build_config.py -v`

Expected: PASS

- [ ] **Step 2: Run the broader pdd sale tests if available in this workspace**

Run: `pytest -k "pdd_sale" -v`

Expected: PASS, or a clear pre-existing failure unrelated to the fallback change.

- [ ] **Step 3: Commit if any verification-driven fix was needed**

Only commit if new edits were made during verification.
