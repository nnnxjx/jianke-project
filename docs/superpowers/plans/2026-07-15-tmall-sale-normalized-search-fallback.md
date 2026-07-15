# Tmall Sale Normalized Search Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `tmall_sale` retry failed or unclickable barcode searches with product name plus specification, strictly normalize-match a standard product, select it, and continue the existing detail workflow.

**Architecture:** Add a dependency-light `normalized_search` module that owns query construction, normalization API parsing, brand extraction, and strict comparison. Keep Selenium state detection and card selection in `TmallShelve`, split into small methods so the barcode and fallback branches can be tested without launching Chrome.

**Tech Stack:** Python 3.12, requests, Selenium 4, pytest

---

## File Structure

- Create `src/tmall_sale/normalized_search.py`: normalization endpoint client and pure matching helpers.
- Modify `src/tmall_sale/main.py`: barcode-state detection, fallback search orchestration, candidate selection, and error messages.
- Create `tests/test_tmall_sale_normalized_search.py`: real unit tests for normalization helpers and lightweight boundary tests for `TmallShelve` search behavior.

### Task 1: Pure Normalization Contract

**Files:**
- Create: `src/tmall_sale/normalized_search.py`
- Create: `tests/test_tmall_sale_normalized_search.py`

- [ ] **Step 1: Write failing tests for fallback query construction and brand extraction**

Add tests that import the wished-for API and assert:

```python
from src.tmall_sale.normalized_search import build_fallback_query, extract_brand


def test_build_fallback_query_joins_name_and_specification():
    assert build_fallback_query("谷维素片（益民）", "10mg*100片") == "谷维素片（益民） 10mg*100片"


def test_extract_brand_uses_last_parenthesized_trade_name_group():
    assert extract_brand("谷维素片(说明)(益民)") == "益民"
    assert extract_brand("谷维素片（益民）") == "益民"
```

Also cover blank/`None` values and empty parentheses.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py -q
```

Expected: collection fails because `src.tmall_sale.normalized_search` does not exist.

- [ ] **Step 3: Implement minimal query and brand helpers**

Create `normalized_search.py` with:

```python
import math
import re


def _clean_value(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def build_fallback_query(product_name, specification):
    return " ".join(filter(None, (_clean_value(product_name), _clean_value(specification))))


def extract_brand(trade_name):
    groups = re.findall(r"[（(]([^（）()]*)[）)]", _clean_value(trade_name))
    non_empty = [group.strip() for group in groups if group.strip()]
    return non_empty[-1] if non_empty else ""
```

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the Task 1 focused command. Expected: all current tests pass.

- [ ] **Step 5: Write failing tests for response parsing and strict comparison**

Define the wished-for `NormalizedProduct`, `parse_normalized_product`, and `is_strict_match` behavior. Tests must prove all three non-empty fields are required and that any brand/common-name/spec difference rejects the candidate.

```python
def payload(trade_name="谷维素片（益民）", common_name="谷维素片", spec="10mg*100片"):
    return {"data": {"trade_name": trade_name, "common_name": common_name, "spec": spec}}


def test_parse_normalized_product_extracts_required_fields():
    assert parse_normalized_product(payload()) == NormalizedProduct("益民", "谷维素片", "10mg*100片")


@pytest.mark.parametrize("field,value", [("trade_name", "谷维素片"), ("common_name", ""), ("spec", "")])
def test_parse_normalized_product_rejects_missing_required_fields(field, value):
    data = payload()
    data["data"][field] = value
    with pytest.raises(NormalizationError):
        parse_normalized_product(data)
```

- [ ] **Step 6: Run the new tests and verify RED**

Expected: import failures for the new types/functions.

- [ ] **Step 7: Implement immutable normalized values and strict equality**

Add a frozen dataclass, `NormalizationError`, response validation, and a comparison that returns true only when the complete dataclasses are equal and all values passed parsing.

- [ ] **Step 8: Run focused tests and verify GREEN**

Expected: query, extraction, parsing, and comparison tests all pass.

- [ ] **Step 9: Write failing tests for the HTTP client**

Use an injected fake `post` callable. Assert the exact endpoint, JSON body, `Content-Type`, finite timeout, `raise_for_status()`, JSON parsing, and conversion to `NormalizationError` for request/HTTP/JSON/response-shape failures.

- [ ] **Step 10: Run HTTP client tests and verify RED**

Expected: failure because `normalize_title` is missing.

- [ ] **Step 11: Implement the HTTP client**

Use:

```python
NORMALIZE_API_URL = "http://drug-api.internal.jianke.com/api/normalize"


def normalize_title(text, post=requests.post, timeout=10):
    try:
        response = post(
            NORMALIZE_API_URL,
            headers={"Content-Type": "application/json"},
            json={"text": text},
            timeout=timeout,
        )
        response.raise_for_status()
        return parse_normalized_product(response.json())
    except NormalizationError:
        raise
    except Exception as exc:
        raise NormalizationError(str(exc)) from exc
```

- [ ] **Step 12: Run focused tests and verify GREEN**

Expected: all normalization module tests pass.

- [ ] **Step 13: Commit Task 1**

```powershell
git add src/tmall_sale/normalized_search.py tests/test_tmall_sale_normalized_search.py
git commit -m "feat: add tmall product normalization matching"
```

### Task 2: Barcode State and Fallback Search

**Files:**
- Modify: `src/tmall_sale/main.py:1-23`
- Modify: `src/tmall_sale/main.py:492-514`
- Modify: `tests/test_tmall_sale_normalized_search.py`

- [ ] **Step 1: Write failing search-flow tests with lightweight fakes**

Create `TmallShelve` using `__new__` so tests never launch Chrome. Attach a fake browser/driver and monkeypatch small boundary methods. Cover:

- Usable barcode result clicks next and never calls fallback or normalization.
- Missing SPU invokes fallback once with `商品名称 + 规格`.
- SPU class containing `readonly` invokes fallback.
- Non-readonly SPU with a persistently disabled next button invokes fallback after the finite wait.

Tests should assert observable calls and return values rather than Selenium implementation details.

- [ ] **Step 2: Run the four search-flow tests and verify RED**

Expected: failure because the small boundary methods and fallback path do not exist.

- [ ] **Step 3: Extract category-search boundary methods**

Add module-level selectors and methods similar to:

```python
SEARCH_INPUT_XPATH = '//span[contains(@class,"header-search")]//input'
SEARCH_BUTTON_XPATH = '//span[contains(@class,"next-input-group-addon")]//button'
RESULT_CONTAINER_XPATH = '//div[contains(@class,"sell-component-general-category-search-result")]'
SPU_RESULT_XPATH = RESULT_CONTAINER_XPATH + '//div[contains(@class,"sell-component-general-category-result-spu")]'
NEXT_BUTTON_XPATH = '//div[contains(@class,"sell-component-general-category-footer")]//div[contains(@class,"right-bar")]//button'
PRODUCT_CARD_XPATH = RESULT_CONTAINER_XPATH + '//div[contains(@class,"sell-component-general-category-product-card")]'
```

Implement `_submit_category_search`, `_find_spu_result`, `_wait_next_enabled`, `_click_next`, and `_fallback_search`. Refactor `search` to keep navigation and the first barcode submission, then choose direct confirmation or fallback based on the three specified barcode failure states.

The finite barcode button wait should be short and explicit (5 seconds) so unclickable results do not stall the full 60-second page timeout.

- [ ] **Step 4: Run the search-flow tests and verify GREEN**

Expected: all four branch tests pass without opening a browser or calling the internal API.

- [ ] **Step 5: Commit barcode branching**

```powershell
git add src/tmall_sale/main.py tests/test_tmall_sale_normalized_search.py
git commit -m "feat: retry unusable tmall barcode searches"
```

### Task 3: Strict Candidate Selection and Failure Semantics

**Files:**
- Modify: `src/tmall_sale/main.py:492-560` (line positions after Task 2 refactor)
- Modify: `tests/test_tmall_sale_normalized_search.py`

- [ ] **Step 1: Write failing candidate-selection tests**

Use fake card objects containing titles and checkbox labels plus an injected/monkeypatched normalizer. Cover:

- Empty `商品名称 + 规格` returns false before submitting a fallback search and sets the fallback-query error category.
- Source query is normalized exactly once.
- Candidate titles are visited in display order.
- The first strict match is selected even when earlier cards partially match.
- Card selection waits for the footer button to enable before clicking next.
- No exact match returns false and clicks no card.
- No titled cards returns false.
- Source normalization failure returns false.
- Candidate normalization failure returns false immediately.
- A strictly matched card whose checkbox/selectable target is missing or raises on click returns false, does not confirm, and sets the selection error category.
- A matched card that cannot enable the footer returns false.

Assert the exact `self.error_message` category for each failure without depending on raw exception wording.

- [ ] **Step 2: Run candidate tests and verify RED**

Expected: failures because `_fallback_search` does not yet normalize, compare, and select candidates.

- [ ] **Step 3: Implement strict fallback candidate selection**

`_fallback_search(df)` must:

1. Build and validate the fallback query.
2. Submit it once.
3. Collect titled product cards in display order.
4. Normalize the source once and each candidate as it is considered.
5. Compare using `is_strict_match`.
6. Click the matched card's checkbox label, wait for enabled next, and click next.
7. Set a specific Chinese `error_message` and return false on every specified failure.

Use relative XPath within a card:

```python
title = card.find_element(By.XPATH, './/div[contains(@class,"card-title")]').text.strip()
checkbox = card.find_element(By.XPATH, './/label[contains(@class,"next-checkbox-wrapper")]')
```

Log source/candidate failures via `trace`, but never select a partial or unverified result.

- [ ] **Step 4: Run all new tests and verify GREEN**

Run:

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py -q
```

Expected: all tests pass.

- [ ] **Step 5: Commit candidate selection**

```powershell
git add src/tmall_sale/main.py tests/test_tmall_sale_normalized_search.py
git commit -m "feat: select strict normalized tmall match"
```

### Task 4: Regression and Final Verification

**Files:**
- Modify only if verification exposes an issue: `src/tmall_sale/main.py`, `src/tmall_sale/normalized_search.py`, `tests/test_tmall_sale_normalized_search.py`

- [ ] **Step 1: Run syntax compilation**

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m py_compile src/tmall_sale/main.py src/tmall_sale/normalized_search.py
```

Expected: exit code 0 and no output.

- [ ] **Step 2: Run the complete new test file**

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py -q
```

Expected: all tests pass.

- [ ] **Step 3: Run the existing `tests/` suite while excluding the known duplicate-name collector**

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests -q --ignore=tests/test_kuaishou_sale_selenium.py
```

Expected: no new failures. The full repository command remains separately blocked by the pre-existing missing `AntiDetectDriver` import and duplicate `test_kuaishou_sale_selenium.py` module names documented before implementation.

- [ ] **Step 4: Inspect final diff and whitespace**

```powershell
git diff --check
git status --short
git diff 00a7fb7 -- src/tmall_sale/main.py src/tmall_sale/normalized_search.py tests/test_tmall_sale_normalized_search.py
```

Expected: no whitespace errors and only the planned implementation/test files changed after the plan commits.

- [ ] **Step 5: Commit any verification-only corrections**

Only if Step 1-4 required changes:

```powershell
git add src/tmall_sale/main.py src/tmall_sale/normalized_search.py tests/test_tmall_sale_normalized_search.py
git commit -m "test: verify tmall normalized search fallback"
```
