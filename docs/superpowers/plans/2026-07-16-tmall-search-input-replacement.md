# Tmall Search Input Replacement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the previous Tmall category-search value with the requested query by sending `Ctrl+A` followed directly by the new text.

**Architecture:** Keep the existing `_submit_category_search` boundary and result lifecycle unchanged. Strengthen its focused fake input so the regression test models a React-controlled field where `clear()` is ineffective, then make the minimal keyboard interaction change.

**Tech Stack:** Python 3.12, Selenium 4, pytest

---

### Task 1: Replace Existing Category Search Text

**Files:**
- Modify: `tests/test_tmall_sale_normalized_search.py`
- Modify: `src/tmall_sale/main.py:555-561`

- [ ] **Step 1: Write the failing controlled-input regression test**

Add a fake controlled input preloaded with a barcode. Its `clear()` records the call but intentionally leaves the value unchanged. Its `send_keys()` models `Ctrl+A` as selecting the complete value and models the next text as replacing that selection; without a selection, text appends.

```python
class FakeControlledSearchInput(FakeBoundaryElement):
    def __init__(self, value):
        super().__init__()
        self.value = value
        self.selection_active = False
        self.events = []

    def click(self):
        self.events.append(("click",))
        super().click()

    def clear(self):
        self.clear_calls += 1
        self.events.append(("clear",))

    def send_keys(self, value):
        self.events.append(("send_keys", value))
        if value == Keys.CONTROL + "a":
            self.selection_active = True
        elif self.selection_active:
            self.value = value
            self.selection_active = False
        else:
            self.value += value
```

Allow `FakeBoundaryBrowser` to receive this input. Exercise the real `_submit_category_search` with a completed result lifecycle and assert:

```python
assert search_input.value == "谷维素片（益民） 10mg*100片"
assert search_input.clear_calls == 0
assert search_input.events == [
    ("click",),
    ("send_keys", Keys.CONTROL + "a"),
    ("send_keys", "谷维素片（益民） 10mg*100片"),
]
assert ("send_keys", Keys.DELETE) not in search_input.events
```

- [ ] **Step 2: Run the new test and verify RED**

Run:

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py::test_submit_category_search_replaces_existing_value_with_ctrl_a -q
```

Expected: FAIL because the current method calls `clear()`, does not click or send `Ctrl+A`, and appends the new query to the preloaded barcode.

- [ ] **Step 3: Implement the minimal keyboard replacement**

Replace the current `clear()` sequence in `_submit_category_search` with exactly:

```python
search_input.click()
search_input.send_keys(Keys.CONTROL + 'a')
search_input.send_keys(text)
```

Do not send `Keys.DELETE`, call `clear()`, or mutate the input with JavaScript.

- [ ] **Step 4: Run the targeted test and full Tmall test file**

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py::test_submit_category_search_replaces_existing_value_with_ctrl_a -q
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m pytest tests/test_tmall_sale_normalized_search.py -q
```

Expected: targeted test passes and all existing 78 tests plus the new regression test pass.

- [ ] **Step 5: Verify compilation and diff**

```powershell
D:\workspace\mis\py-rpa\.venv\Scripts\python.exe -m py_compile src/tmall_sale/main.py
git diff --check
git diff -- src/tmall_sale/main.py tests/test_tmall_sale_normalized_search.py
```

Expected: compilation and whitespace checks pass; production diff contains only the three input interaction lines.

- [ ] **Step 6: Commit**

```powershell
git add src/tmall_sale/main.py tests/test_tmall_sale_normalized_search.py
git commit -m "fix: replace tmall category search text"
```
