# PDD Sale Base Flow Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extract the canonical `main.py` publish workflow into a shared base flow so `main.py`, `main_chrome.py`, and `main_edge.py` differ only by browser startup behavior.

**Architecture:** Treat current `src/pdd_sale/main.py` as the source of truth and move its workflow into `src/pdd_sale/base_flow.py`. Convert the three entry scripts into thin subclasses or wrappers that keep the public `PDD_Sale` entry point and `__main__` execution path while delegating all business logic to the shared base class.

**Tech Stack:** Python, pytest, AST/text-based structural tests, Selenium-based runtime code, `apply_patch` edits

---

## File Map

- Create: `src/pdd_sale/base_flow.py`
  - Canonical shared workflow copied from current `main.py`
  - Shared helpers, OTC / RX logic, AB / legacy routing, SKU / submit flow
- Modify: `src/pdd_sale/main.py`
  - Reduce to thin default-browser entry wrapper around the shared base flow
- Modify: `src/pdd_sale/main_chrome.py`
  - Reduce to thin Chrome entry wrapper around the shared base flow
- Modify: `src/pdd_sale/main_edge.py`
  - Reduce to thin Edge entry wrapper around the shared base flow
- Modify: `tests/test_pdd_sale_build_config.py`
  - Move canonical workflow assertions from `main.py` to `base_flow.py`
  - Add structural assertions for thin wrappers and shared-base adoption

## Task 1: Add Failing Tests For The New Canonical Module

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add helper paths and read functions for the new shared module, then add tests asserting `base_flow.py` becomes the canonical home of the publish workflow helpers.

```python
BASE_FLOW_FILE = ROOT / "src" / "pdd_sale" / "base_flow.py"


def read_base_flow_text() -> str:
    return BASE_FLOW_FILE.read_text(encoding="utf-8")


def test_pdd_sale_base_flow_exists() -> None:
    assert BASE_FLOW_FILE.exists()


def test_pdd_sale_base_flow_defines_canonical_helpers() -> None:
    tree = ast.parse(read_base_flow_text(), filename=str(BASE_FLOW_FILE))
    method_names = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }

    assert "process_single_product" in method_names
    assert "detect_category_page_mode" in method_names
    assert "handle_ab_otc_category" in method_names
    assert "fill_otc_basic_info" in method_names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "base_flow_exists or base_flow_defines_canonical_helpers" -v -p no:asyncio`
Expected: FAIL because `src/pdd_sale/base_flow.py` does not exist yet.

- [ ] **Step 3: Write minimal implementation**

Create `src/pdd_sale/base_flow.py` with a minimal skeleton:

```python
class BasePDDSaleFlow:
    def process_single_product(self, index, df):
        raise NotImplementedError

    def detect_category_page_mode(self):
        raise NotImplementedError

    def handle_ab_otc_category(self, df, productData):
        raise NotImplementedError

    def fill_otc_basic_info(self, *args, **kwargs):
        raise NotImplementedError
```

Do not move the full implementation yet.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "base_flow_exists or base_flow_defines_canonical_helpers" -v -p no:asyncio`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/base_flow.py tests/test_pdd_sale_build_config.py
git commit -m "test: add base flow refactor scaffolding checks"
```

## Task 2: Add Failing Tests For Thin Entry Wrappers

**Files:**
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that require each entry script to import the shared base and keep only a thin `PDD_Sale` wrapper.

```python
CHROME_FILE = ROOT / "src" / "pdd_sale" / "main_chrome.py"
EDGE_FILE = ROOT / "src" / "pdd_sale" / "main_edge.py"


def test_entry_scripts_import_base_flow() -> None:
    for file_path in (MAIN_FILE, CHROME_FILE, EDGE_FILE):
        text = file_path.read_text(encoding="utf-8")
        assert "base_flow" in text
        assert "BasePDDSaleFlow" in text


def test_entry_scripts_keep_public_pdd_sale_class() -> None:
    for file_path in (MAIN_FILE, CHROME_FILE, EDGE_FILE):
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        class_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
        assert "PDD_Sale" in class_names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "entry_scripts_import_base_flow or keep_public_pdd_sale_class" -v -p no:asyncio`
Expected: FAIL because the entry files do not yet import or subclass the shared base.

- [ ] **Step 3: Write minimal implementation**

Temporarily update each entry script to import the shared base and define:

```python
from src.pdd_sale.base_flow import BasePDDSaleFlow


class PDD_Sale(BasePDDSaleFlow):
    pass
```

This is only the minimum shape to satisfy the test.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "entry_scripts_import_base_flow or keep_public_pdd_sale_class" -v -p no:asyncio`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/base_flow.py src/pdd_sale/main.py src/pdd_sale/main_chrome.py src/pdd_sale/main_edge.py tests/test_pdd_sale_build_config.py
git commit -m "test: require pdd entry scripts to use shared base flow"
```

## Task 3: Move Canonical Workflow Into `base_flow.py`

**Files:**
- Modify: `src/pdd_sale/base_flow.py`
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Move the existing canonical workflow assertions away from `main.py` and make them target `base_flow.py` instead.

Representative changes:

```python
def test_pdd_sale_base_flow_process_routes_by_detected_page_mode() -> None:
    text = read_base_flow_text()

    assert "page_mode = self.detect_category_page_mode()" in text
    assert 'if page_mode == "legacy":' in text
    assert 'elif page_mode == "ab":' in text


def test_pdd_sale_base_flow_waits_for_ab_standard_properties_before_next_step() -> None:
    text = read_base_flow_text()

    assert "wait_for_ab_standard_properties_ready()" in text
```

Update the old `main.py`-targeted tests so they either point to `base_flow.py` or are replaced by entry-wrapper checks.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "base_flow_process_routes_by_detected_page_mode or base_flow_waits_for_ab_standard_properties_before_next_step" -v -p no:asyncio`
Expected: FAIL because `base_flow.py` still only contains a stub.

- [ ] **Step 3: Write minimal implementation**

Copy the current canonical `PDD_Sale` workflow from `src/pdd_sale/main.py` into `src/pdd_sale/base_flow.py` as `BasePDDSaleFlow`, preserving behavior and only making the changes needed to:

1. move imports with the class
2. initialize shared state in the base class
3. replace direct browser construction with a protected `_create_browser()` hook

The class should keep the full logic currently in `main.py`, including:

- `_parse_simple_date()`
- page-mode detection
- AB OTC / RX flow
- current OTC drug-name composition
- current commented-out `server_verify(df)` behavior if still present in canonical logic at edit time

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "base_flow_" -v -p no:asyncio`
Expected: PASS for the new `base_flow.py`-targeted structural checks.

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/base_flow.py tests/test_pdd_sale_build_config.py
git commit -m "refactor: move canonical pdd sale workflow into base flow"
```

## Task 4: Rewire `main.py` As The Default-Browser Wrapper

**Files:**
- Modify: `src/pdd_sale/main.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add a focused wrapper test that requires `main.py` to subclass the base flow and provide browser construction without redefining the canonical workflow methods.

```python
def test_main_py_is_thin_default_browser_wrapper() -> None:
    text = read_main_text()

    assert "class PDD_Sale(BasePDDSaleFlow):" in text
    assert "def _create_browser(self):" in text
    assert "undriver_detection()" in text
    assert "def process_single_product" not in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "thin_default_browser_wrapper" -v -p no:asyncio`
Expected: FAIL because `main.py` still carries the full workflow.

- [ ] **Step 3: Write minimal implementation**

Replace `src/pdd_sale/main.py` with a thin wrapper around `BasePDDSaleFlow`:

```python
from common.utils.driver import undriver_detection
from src.pdd_sale.base_flow import BasePDDSaleFlow


class PDD_Sale(BasePDDSaleFlow):
    def _create_browser(self):
        return undriver_detection()
```

Preserve direct script execution:

```python
if __name__ == "__main__":
    pdd_automation = PDD_Sale()
    pdd_automation.start()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "thin_default_browser_wrapper" -v -p no:asyncio`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/main.py tests/test_pdd_sale_build_config.py
git commit -m "refactor: slim default pdd sale entry script"
```

## Task 5: Rewire Chrome And Edge Wrappers

**Files:**
- Modify: `src/pdd_sale/main_chrome.py`
- Modify: `src/pdd_sale/main_edge.py`
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing test**

Add tests that require Chrome and Edge entry scripts to be thin wrappers and to no longer define duplicated business-flow methods.

```python
def test_chrome_and_edge_are_thin_browser_wrappers() -> None:
    for file_path, browser_ctor in (
        (CHROME_FILE, "sincerely_detection"),
        (EDGE_FILE, "sincerely_detection"),
    ):
        text = file_path.read_text(encoding="utf-8")
        assert "class PDD_Sale(BasePDDSaleFlow):" in text
        assert "def _create_browser(self):" in text
        assert browser_ctor in text
        assert "def process_single_product" not in text
        assert "def fill_otc_basic_info" not in text
```

If the actual browser constructors differ between the two files, assert the correct concrete constructor per file rather than forcing the same one.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "chrome_and_edge_are_thin_browser_wrappers" -v -p no:asyncio`
Expected: FAIL because both files still contain duplicated flow logic.

- [ ] **Step 3: Write minimal implementation**

Replace both files with thin wrappers analogous to `main.py`, preserving:

1. `PDD_Sale` class name
2. browser-specific constructor hook
3. `if __name__ == "__main__":` execution path

Do not keep any duplicated OTC / RX / SKU / submit methods in either file.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -k "chrome_and_edge_are_thin_browser_wrappers" -v -p no:asyncio`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/main_chrome.py src/pdd_sale/main_edge.py tests/test_pdd_sale_build_config.py
git commit -m "refactor: slim chrome and edge pdd sale entry scripts"
```

## Task 6: Run Full Structural Verification

**Files:**
- Modify: `src/pdd_sale/base_flow.py`
- Modify: `src/pdd_sale/main.py`
- Modify: `src/pdd_sale/main_chrome.py`
- Modify: `src/pdd_sale/main_edge.py`
- Modify: `tests/test_pdd_sale_build_config.py`
- Test: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Run the full test file**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -v -p no:asyncio`
Expected: PASS

- [ ] **Step 2: Fix remaining issues with the smallest change necessary**

If tests fail, update only the files listed above and keep changes focused on the refactor.

- [ ] **Step 3: Re-run the full test file**

Run: `python -m pytest tests/test_pdd_sale_build_config.py -v -p no:asyncio`
Expected: PASS

- [ ] **Step 4: Review the final diff**

Run: `git diff -- "src/pdd_sale/base_flow.py" "src/pdd_sale/main.py" "src/pdd_sale/main_chrome.py" "src/pdd_sale/main_edge.py" "tests/test_pdd_sale_build_config.py" "docs/superpowers/specs/2026-04-22-pdd-sale-base-flow-refactor-design.md" "docs/superpowers/plans/2026-04-22-pdd-sale-base-flow-refactor.md"`
Expected: only shared-base extraction, thin-entry rewiring, and test updates.

- [ ] **Step 5: Commit**

```bash
git add src/pdd_sale/base_flow.py src/pdd_sale/main.py src/pdd_sale/main_chrome.py src/pdd_sale/main_edge.py tests/test_pdd_sale_build_config.py docs/superpowers/specs/2026-04-22-pdd-sale-base-flow-refactor-design.md docs/superpowers/plans/2026-04-22-pdd-sale-base-flow-refactor.md
git commit -m "refactor: extract shared pdd sale base flow"
```
