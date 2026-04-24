# JD Category Selection Robustness Design

## Background

`src/jd_drug_sale/main.py` selects JD categories from the publish page by clicking fixed first, second, third, and optional fourth columns.

The recent JD page update changed the category item structure:

1. the visible category text now lives under `.vc-category-column__name`
2. the outer clickable row also contains arrow and tooltip child nodes
3. later columns may appear after an async render delay instead of immediately after the previous click

The first compatibility fix already switched text matching from the outer item node to the inner name node. The next step is to make the flow more resilient to delayed column rendering and partially empty intermediate containers without broadening scope beyond JD category selection.

## Goals

1. Keep the existing `catalog_choose()` entry point.
2. Improve stability when the next category column renders late.
3. Fail with clear level-specific messages when a category or next-step load does not appear.
4. Limit changes to JD category selection in `src/jd_drug_sale/main.py`.

## Non-Goals

1. Do not redesign the downstream OTC or RX product flow.
2. Do not build a generic tree-navigation abstraction for unrelated pages.
3. Do not add JS-based DOM scanning or a large selector fallback matrix in this iteration.

## Approaches Considered

### 1. Keep inline clicks and add sleeps

Continue clicking each level directly inside `catalog_choose()` and only increase waits around the existing code.

Pros:

- smallest textual diff

Cons:

- keeps logic duplicated across four levels
- still mixes click logic, wait logic, and error handling together
- fragile if one level needs slightly different readiness checks

### 2. Add a small per-level helper and explicit next-column waits

Extract one small helper that:

1. waits for a target column container
2. finds the category by `.vc-category-column__name`
3. clicks the containing row
4. waits for the next column to contain selectable items when another level is expected

Pros:

- modest change size
- clearer control flow
- directly addresses delayed render behavior

Cons:

- introduces one local helper function

### 3. Build a generic category-tree navigator

Generalize the JD widget into a reusable dynamic tree navigator with selector probing and broader state detection.

Pros:

- strongest long-term abstraction

Cons:

- too large for the current compatibility issue
- would add complexity without current evidence that other flows need it

## Chosen Design

Use approach 2.

Keep `catalog_choose()` as the orchestration method, but move the repeated per-level behavior into a small local helper. The method remains responsible for:

1. opening the page
2. dismissing alerts
3. waiting for the category widget root
4. selecting levels one by one
5. clicking `下一步`

The helper becomes responsible for one level at a time.

## Helper Responsibilities

Add a small helper inside `catalog_choose()` with inputs:

1. `column_index`
2. `catalog_name`
3. `next_column_index` or equivalent indicator of whether another level is expected
4. `level_label` for error reporting

Behavior:

1. wait for the requested column container to exist
2. locate the requested category name within that column using `.vc-category-column__name`
3. click the ancestor `.vc-category-column__item`
4. if another level is expected, wait until the indexed next column shows fresh selectable content for the new parent selection

This keeps the matching anchored to the new DOM shape while avoiding hard-coded assumptions that the next column is ready immediately after a click.

## Waiting Strategy

The current method only waits for the overall `.vc-category-select__content` root once. That is not enough when the root is present but later columns are still empty.

The new waiting strategy is:

1. wait for the category widget root once at the beginning
2. before each click, wait for the target column container
3. before clicking, capture a lightweight snapshot of the indexed next column, such as its current concatenated text or item count
4. after each click except the last required level, wait until that same indexed next column changes from the pre-click snapshot and contains one or more `.vc-category-column__name` nodes

The next-column wait is condition-based, not sleep-based. Existing short random waits can remain around UI actions, but correctness should depend on DOM readiness rather than timing alone.

The wait must be correlated to the click that just happened. A plain check like "next column has at least one name node" is not sufficient, because stale content from a previous selection could satisfy it.

## Error Handling

Preserve the current explicit failure reporting style and make it more specific.

Two failure classes are needed:

1. category not found in current column
2. current category clicked, but the next column never loaded selectable content

Example messages:

- `未找到一级类目: 医药`
- `一级类目已点击，但二级类目未加载`

This distinction matters during troubleshooting because it separates bad input data from JD page render delays or layout regressions.

## Optional Fourth Level

If `类目四` is effectively empty, skip the fourth-level selection entirely. This includes:

1. Python `None`
2. pandas-style missing values whose string form is `nan`
3. empty strings
4. whitespace-only strings

If `类目四` is present, treat it exactly like the first three levels except that no next-column wait is required after its click.

## Test Strategy

Keep the existing source-level regression test that checks the implementation targets `.vc-category-column__name`.

Add one more lightweight regression test that asserts the JD category-selection code includes:

1. a per-level helper for category selection
2. a click-correlated next-column readiness check based on state change, not just existence
3. the new delayed-load error wording

This remains intentionally lightweight because the current test suite around this flow is source-based rather than browser-driven.

## Implementation Boundaries

Files in scope:

1. `src/jd_drug_sale/main.py`
2. `tests/test_jd_drug_sale_category_selectors.py`

Files out of scope for this iteration:

1. OTC / RX form-filling logic
2. non-JD sale scripts unless a later follow-up explicitly requests parity updates
