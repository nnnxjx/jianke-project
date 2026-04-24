# JD Category Selection Robustness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `src/jd_drug_sale/main.py` select JD categories reliably when later columns render asynchronously, while keeping the current flow and improving failure messages.

**Architecture:** Keep `catalog_choose()` as the entry point, but move per-level category work into a small local helper. Each level should wait for its own column, click the requested `.vc-category-column__name`, and if another level is expected, verify that the indexed next column changed and now contains selectable items before proceeding.

**Tech Stack:** Python, Selenium WebDriver, pytest, source-level regression tests

---

## File Map

- Modify: `src/jd_drug_sale/main.py`
  - Responsibility: JD publish flow and category selection implementation.
- Modify: `tests/test_jd_drug_sale_category_selectors.py`
  - Responsibility: source-level regression coverage for selector targeting and new wait/error behavior.
- Reference only: `docs/superpowers/specs/2026-04-23-jd-category-selection-robustness-design.md`
  - Responsibility: approved design constraints and boundaries.

## Task 1: Strengthen Regression Coverage First

**Files:**
- Modify: `tests/test_jd_drug_sale_category_selectors.py`
- Reference: `docs/superpowers/specs/2026-04-23-jd-category-selection-robustness-design.md`
- Test: `tests/test_jd_drug_sale_category_selectors.py`

- [ ] **Step 1: Write the failing test**

Add new tests that lock in the intended robustness signals in `src/jd_drug_sale/main.py`.

```python
def test_jd_drug_sale_waits_for_next_column_state_change() -> None:
    text = read_main_text()

    assert "def select_category_level(" in text
    assert "next_column_snapshot" in text
    assert "一级类目已点击，但二级类目未加载" in text


def test_jd_drug_sale_treats_blank_fourth_level_as_missing() -> None:
    text = read_main_text()

    assert 'text.lower() != "nan"' in text
    assert 'str(value).strip()' in text
```

The exact helper name can differ, but the final test should assert all of the following:

1. there is a dedicated per-level helper inside `catalog_choose()`
2. next-column waiting is based on a state-change snapshot, not only presence
3. delayed-load error text exists
4. fourth-level empties are normalized before deciding whether to skip level four

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
pytest -p no:asyncio tests/test_jd_drug_sale_category_selectors.py
```

Expected:

1. the new test fails because current code has no next-column snapshot wait
2. the existing selector test still passes

- [ ] **Step 3: Stop at the red phase**

Do not modify production code in Task 1. This task exists only to create the failing regression coverage and verify that it fails for the expected reasons. Production changes happen in Task 2.

- [ ] **Step 4: Run test to verify it passes after Task 2**

Run the same command after finishing Task 2:

```bash
pytest -p no:asyncio tests/test_jd_drug_sale_category_selectors.py
```

Expected:

1. all JD selector tests pass

- [ ] **Step 5: Commit**

```bash
git add tests/test_jd_drug_sale_category_selectors.py src/jd_drug_sale/main.py
git commit -m "fix: harden jd category selection waits"
```

Only do this if the human explicitly requests a commit.

## Task 2: Implement Per-Level Selection and Click-Correlated Waits

**Files:**
- Modify: `src/jd_drug_sale/main.py`
- Test: `tests/test_jd_drug_sale_category_selectors.py`

- [ ] **Step 1: Identify the exact edit area**

Work only inside `catalog_choose()` in `src/jd_drug_sale/main.py` unless a tiny local helper outside the method becomes strictly necessary.

Keep these existing responsibilities unchanged:

1. open the JD publish page
2. dismiss alert if present
3. wait for the category widget root
4. click `下一步`

- [ ] **Step 2: Add the local per-level helper**

Implement a helper with a shape close to this:

```python
def select_category_level(
    column_index,
    catalog_name,
    level_name,
    next_column_index=None,
    next_level_name=None,
):
    ...
```

Helper responsibilities:

1. normalize `catalog_name` to a stripped string for matching
2. build the current-column item XPath using `.vc-category-column__name`
3. wait for the indexed column container to exist
4. click the matching ancestor item with `self.driver.safe_click(...)`
5. if `next_column_index` is provided, wait for the indexed next column to change from its pre-click snapshot and contain at least one name node

- [ ] **Step 3: Implement snapshot-based next-column waiting**

Before the click, capture lightweight state for the indexed next column using browser JS or a Selenium text lookup. Keep it minimal.

Use a helper or inline closure similar to:

```python
def read_column_snapshot(column_index):
    script = """
    const columns = document.querySelectorAll('.vc-category-select__content > .vc-category-column');
    const column = columns[arguments[0] - 1];
    if (!column) return null;
    const names = Array.from(column.querySelectorAll('.vc-category-column__name'))
        .map((node) => node.textContent.trim())
        .filter(Boolean);
    return JSON.stringify({count: names.length, text: names.join('|')});
    """
    return self.browser.execute_script(script, column_index)
```

The post-click wait should require both:

1. the next-column snapshot differs from the pre-click snapshot
2. the next column contains one or more `.vc-category-column__name` nodes

Use `WebDriverWait(...).until(...)` instead of adding more fixed sleeps.

- [ ] **Step 4: Add precise error messages**

Use explicit messages for both failure types.

Examples:

```python
self.error_message = f"未找到{level_name}类目: {catalog_name}"
self.error_message = f"{level_name}类目已点击，但{next_level_name}类目未加载"
```

Required level labels:

1. `一级`
2. `二级`
3. `三级`
4. `四级`

- [ ] **Step 5: Handle optional fourth level cleanly**

Add a tiny predicate or inline check that treats all of the following as missing fourth-level input:

1. `None`
2. string form `nan`
3. empty string
4. whitespace-only string

Example shape:

```python
def has_category_value(value):
    text = "" if value is None else str(value).strip()
    return bool(text) and text.lower() != "nan"
```

- [ ] **Step 6: Rewire `catalog_choose()` to use the helper sequentially**

The call order should remain simple:

```python
select_category_level(1, first_catalog_name, "一级", 2, "二级")
select_category_level(2, second_catalog_name, "二级", 3, "三级")
select_category_level(3, third_catalog_name, "三级", 4, "四级")
if has_category_value(fourth_catalog_name):
    select_category_level(4, fourth_catalog_name, "四级")
```

If no fourth level is expected, the third-level call should not wait for a fourth column.

- [ ] **Step 7: Keep the change set narrow**

Do not refactor unrelated OTC / RX logic.
Do not touch `scripts/shelves/jd/jd-rpa-1.0.7.py` in this scoped implementation unless parity is explicitly requested during execution.

- [ ] **Step 8: Run targeted tests**

Run:

```bash
pytest -p no:asyncio tests/test_jd_drug_sale_category_selectors.py
python -m py_compile "src/jd_drug_sale/main.py" "tests/test_jd_drug_sale_category_selectors.py"
```

Expected:

1. pytest reports all JD selector tests passing
2. `py_compile` exits successfully with no syntax errors

- [ ] **Step 9: Commit**

```bash
git add src/jd_drug_sale/main.py tests/test_jd_drug_sale_category_selectors.py
git commit -m "fix: harden jd category selection waits"
```

Only do this if the human explicitly requests a commit.

## Task 3: Final Verification and Review Handoff

**Files:**
- Verify: `src/jd_drug_sale/main.py`
- Verify: `tests/test_jd_drug_sale_category_selectors.py`

- [ ] **Step 1: Re-run the focused verification commands fresh**

Run:

```bash
pytest -p no:asyncio tests/test_jd_drug_sale_category_selectors.py
python -m py_compile "src/jd_drug_sale/main.py" "tests/test_jd_drug_sale_category_selectors.py"
```

Expected:

1. all targeted tests pass
2. syntax verification passes

- [ ] **Step 2: Inspect the diff for scope control**

Run:

```bash
git diff -- src/jd_drug_sale/main.py tests/test_jd_drug_sale_category_selectors.py
```

Expected:

1. changes are limited to JD category selection and its regression test
2. no unrelated flow edits appear

- [ ] **Step 3: Summarize residual risk honestly**

Document that verification is still source-based rather than browser-driven. The runtime behavior should be manually smoke-tested on the JD page when convenient, especially around slow-loading category columns.

- [ ] **Step 4: Commit**

```bash
git add src/jd_drug_sale/main.py tests/test_jd_drug_sale_category_selectors.py
git commit -m "fix: harden jd category selection waits"
```

Only do this if the human explicitly requests a commit.
