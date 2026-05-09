# PDD Sale AB Manual Category Fallback Design

## Background

`src/pdd_sale/base_flow.py` already supports the newer PDD AB category page.
That flow currently waits for the page to render recommended categories and requires one recommended item to already be selected before continuing.

The new requirement changes that assumption:

1. if the system does not recommend any category, the flow should still continue
2. if the recommended category's first-level category does not match the Excel first-level category, the flow should switch to manual category selection
3. manual category selection should choose the first-level category from Excel as either `处方药` or `OTC药品`
4. after choosing the first-level category, the second, third, and fourth levels should each default to the first available option

This is only for the AB page. Legacy category handling should remain unchanged.

## Goals

1. keep the existing AB page flow when recommendation is usable
2. allow the AB page to proceed when no recommendation is available
3. auto-fallback to manual category selection when recommendation conflicts with Excel first-level category
4. keep downstream standard-product search, goods-form entry, SKU, and submit logic unchanged

## Non-Goals

1. do not change legacy category-page behavior
2. do not introduce detailed matching against Excel second, third, or fourth category names
3. do not redesign OTC or RX standard-product matching logic

## Approaches Considered

### 1. Broaden AB readiness and add post-wait fallback

Keep `wait_for_ab_category_ready()` as the AB-page gate, but redefine readiness so it means the page is ready to be handled rather than requiring a recommended selection.
After the wait completes, inspect the recommendation area:

1. if a selected recommendation exists and its first-level category matches Excel, continue as-is
2. otherwise open manual category selection and choose categories automatically

Pros:

- smallest change to current control flow
- keeps AB preparation centralized
- avoids touching downstream OTC and RX logic

Cons:

- `wait_for_ab_category_ready()` becomes broader than its original name suggests

### 2. Keep the current wait strict and add a second recovery path after failure

Let `wait_for_ab_category_ready()` fail when no recommendation exists, then catch that case and branch into manual category selection elsewhere.

Pros:

- minimal change inside the existing wait helper

Cons:

- mixes failure handling with expected business behavior
- makes the AB pre-step harder to reason about
- requires parsing timeout failures to decide whether to recover

### 3. Move all category decision logic into the OTC and RX AB handlers

Each AB handler would decide recommendation acceptance vs manual selection on its own.

Pros:

- keeps business context close to OTC and RX handlers

Cons:

- duplicates AB category-decision logic
- increases risk of OTC and RX behavior drifting apart

## Chosen Design

Use approach 1.

`wait_for_ab_category_ready()` should become a general AB category readiness helper. It should no longer require that the page has already selected a recommended category. It only needs to confirm that the AB category area and standard-product area are sufficiently loaded for the script to decide whether to accept recommendation or switch to manual selection.

## AB Readiness Rules

The readiness wait should succeed once these conditions are met:

1. the category panel exists: `//*[@id="selectedCateId"]`
2. the standard-product panel exists: `//*[@id="standardPropertyId"]`
3. the page has rendered either:
   - at least one recommendation item, or
   - the no-recommendation manual-selection block

This changes the meaning from "recommended category has been selected" to "the page has finished loading enough category state for the script to act."

If neither recommendation items nor the no-recommendation block appear before timeout, the helper should still fail with a clear AB category readiness error.

## Recommendation Decision Rules

After AB readiness succeeds, add a dedicated decision helper.

### Determine expected first-level category

Use Excel `一级分类` with a simple contains rule:

1. if the text contains `处方药`, expected first-level category is `处方药`
2. otherwise expected first-level category is `OTC药品`

### Accept system recommendation

If the AB page already has a selected recommended category card, read its text and compare only the first-level category portion against the expected first-level category.

Examples:

- `OTC药品 > OTC药品 > 妇科用药` matches expected `OTC药品`
- `处方药 > 处方药 > 妇科用药` matches expected `处方药`

If the first-level category matches, do nothing and continue.

### Trigger manual category selection

Switch to manual category selection in either of these cases:

1. the page shows no recommendation and exposes the `选择分类` entry
2. the page has a selected recommendation but its first-level category does not match the expected first-level category, so the script should click `手动选择商品分类`

## Manual Category Selection Flow

The AB manual-selection helper should:

1. open the manual category modal from either available entry point
2. select the first-level category by visible text:
   - `处方药`
   - `OTC药品`
3. for the second, third, and fourth columns, click the first available category item in each column if present
4. click `确认`
5. wait until the modal closes and the category panel returns to the page

The helper should not try to match Excel second, third, or fourth category names. The requirement is to default each of those levels to the first available option.

Because the modal may render columns progressively, the helper should wait briefly after each click for the next column's first selectable item to appear.

## Code Shape

Keep the existing AB flow shape and add a small set of focused helpers:

1. a helper to infer expected first-level category from Excel `一级分类`
2. a helper to read the selected AB recommendation text, if present
3. a helper to decide whether AB manual selection is required
4. a helper to perform AB manual category selection through the modal

`prepare_ab_category_page(...)` should remain the shared AB pre-step, but after filling images and title it should:

1. call the updated `wait_for_ab_category_ready()`
2. ensure the category is acceptable or complete manual fallback before returning success

OTC and RX AB handlers should stay unchanged except for relying on this updated shared preparation behavior.

## Error Handling

Keep errors explicit for the new failure points:

1. AB page category area never reached a usable state
2. manual category entry button not found
3. expected first-level category option not found in the modal
4. manual category confirmation failed

Existing downstream errors for standard-product matching and goods-form transitions should remain unchanged.

## Testing Strategy

Add focused unit tests around deterministic decision logic.

Recommended scope:

1. expected first-level category resolves to `处方药` when Excel text contains `处方药`
2. expected first-level category resolves to `OTC药品` otherwise
3. AB readiness succeeds for recommendation-present state
4. AB readiness succeeds for no-recommendation state with manual-selection block
5. recommendation is accepted when selected first-level category matches expected
6. manual fallback is required when there is no selected recommendation
7. manual fallback is required when selected recommendation first-level category mismatches expected

UI-heavy modal-click behavior can remain lightly tested or untested at unit level if current test style makes that expensive; the core priority is the branching logic.

## Risks And Mitigation

### Risk

The AB page may expose slightly different button text depending on whether recommendation exists.

### Mitigation

Support both entry points explicitly:

1. `选择分类` in the no-recommendation block
2. `手动选择商品分类` in the recommendation block

### Risk

Some modal levels may not render a next column instantly after selection.

### Mitigation

Use bounded waits between level clicks and only require the first available option in each subsequent column.

## Implementation Summary

Implementation should proceed in this order:

1. loosen `wait_for_ab_category_ready()` so it accepts both recommendation and no-recommendation AB states
2. add first-level-category expectation and comparison helpers
3. add AB manual category modal automation
4. integrate the fallback into `prepare_ab_category_page(...)`
5. add or update focused tests for the new branching logic
