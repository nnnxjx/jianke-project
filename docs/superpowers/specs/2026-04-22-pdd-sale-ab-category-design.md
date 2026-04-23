# PDD Sale AB Category Compatibility Design

## Background

`src/pdd_sale/main.py` currently assumes that `/goods/category` always opens the legacy category-selection page.
That flow requires the script to:

1. enter the category page
2. manually select category
3. search and select a standard product
4. click publish to enter the goods form
5. upload images and continue the existing SKU and submit flow

Some stores are now routed to a new AB-tested page. In that page the order is different:

1. upload product images first
2. enter title
3. wait for the system to auto-recommend and select category
4. search the standard product
5. click the next-step button to enter the goods form
6. continue with the same downstream OTC / RX handling and submission behavior

The user requirement is explicit: for the new page, the script must not validate or override the recommended category. If the page has selected any recommended category, the flow should continue without interception.

## Goals

1. Keep legacy stores working exactly as they do now.
2. Add support for the new AB page with the smallest safe change set.
3. Preserve the existing OTC and RX differences after the category-entry step.
4. Avoid duplicating the entire downstream goods-edit flow.

## Non-Goals

1. Do not redesign OTC / RX matching rules.
2. Do not add category correctness validation for the AB page.
3. Do not refactor unrelated product types.

## Approaches Considered

### 1. Split category entry from downstream handling

Introduce an explicit page-mode detection step, then branch into:

- legacy category-entry flow
- AB auto-category-entry flow

After that, rejoin into OTC / RX-specific standard-product and form-filling logic.

Pros:

- smallest behavioral surface change
- clean compatibility point
- maximizes reuse of current OTC / RX logic

Cons:

- requires extracting some logic from the current `handle_otc_category()` and `handle_rx_category()` methods

### 2. Inline AB compatibility inside OTC and RX handlers

Each handler would detect old/new page mode and perform its own entry sequence.

Pros:

- simple local edits in each branch

Cons:

- duplicates page-detection and shared pre-step behavior
- makes later maintenance harder

### 3. Rewrite the whole publish flow into a single unified pipeline

Pros:

- conceptually clean end state

Cons:

- too risky for a compatibility fix
- expands beyond the current requirement

## Chosen Design

Use approach 1: split page entry from downstream OTC / RX handling.

## Page Detection

Add a lightweight detector after opening `https://mms.pinduoduo.com/goods/category`.

### Legacy page signals

- `//div[@class="cate-container"]`

### AB page signals

- `//*[@id="goodsCarouselId"]`
- `//*[@id="goodsNameId"]`
- page title text such as `发布新商品`

Detection rules:

1. Use only immediately available, pre-interaction markers for first-pass detection.
2. If AB markers are present, treat the page as AB mode.
3. Else if `cate-container` is present, treat the page as legacy mode.
4. Else perform a short bounded wait and re-check the same pre-interaction markers.
5. If neither layout is identified after the bounded wait, fail with a clear unsupported-layout error.

This ordering matters because the AB page no longer exposes the legacy category tree and should not wait on it. Detection must not depend on `selectedCateId` or `standardPropertyId`, because those are part of the later AB readiness state after image upload and title entry, not reliable initial page-mode markers.

## Flow Changes

### Existing high-level flow

`process_single_product()` currently:

1. opens category page
2. assumes legacy category tree exists
3. dispatches to OTC / RX handlers
4. runs SKU / inventory
5. verifies shipping config
6. submits product

### New high-level flow

`process_single_product()` should become:

1. open category page
2. detect page mode
3. dispatch by page mode and product type
4. run existing SKU / inventory logic
5. run existing shipping selection logic
6. run existing submit logic

## Handler Structure

Keep OTC and RX as the business split, but break each handler into two stages.

### Stage A: page-entry stage

Legacy OTC:

- select category by keyword search
- search standard product
- click publish to enter goods form

Legacy RX:

- select category from category tree
- search standard product
- click publish to enter goods form

AB OTC and AB RX:

- upload images on category page
- fill title on category page
- wait for recommendation area and standard-product search area
- do not validate or modify the selected recommended category
- perform product-type-specific standard search
- click `下一步, 完善商品信息`

### Stage B: goods-form stage

After entering the normal goods edit page:

- OTC continues to `fill_otc_basic_info(...)`
- RX continues to `fill_rx_basic_info(df)`
- both then reuse existing SKU, shipping, and submit logic unchanged

## AB Page Behavior Details

### Shared AB pre-step

Add a shared helper for the new category page that:

1. uploads images using the existing `upload_images(productData)` capability adapted to the AB upload area selectors
2. fills title in the AB page title input
3. preserves the existing `self.firstimage` side effect used later by SKU preview image selection
4. waits until the recommendation panel and standard-product block are ready

Because the user requirement says not to intercept category recommendation, the helper only checks that the page has progressed enough for standard-product search. It does not compare recommended category text against Excel data.

The wait condition still needs to observe that the page has actually finished its auto-category step. Concretely, the helper should wait for:

1. the recommendation container to exist
2. at least one recommendation item to be rendered
3. one recommendation item to be in the selected state, or equivalent selected-category text to be non-empty
4. the standard-product search block to be visible

This is a readiness wait only. It does not validate whether the selected recommendation is semantically correct.

### AB standard-product search

After the shared pre-step:

- OTC uses the AB page's `搜索标品` input and existing OTC matching rules
- RX uses the same AB page `搜索标品` input and existing RX matching rules

The matching logic itself should stay as close as possible to the current implementation:

- OTC still supports placeholder-driven search choice where applicable
- RX still normalizes `批准文号` before searching
- both still use current multi-result matching rules and current error messages where possible

### Entering the goods form

On the AB page the transition button is `下一步, 完善商品信息` rather than the legacy publish button.

After clicking it, wait for the normal goods form root such as `//div[@id="goods-basic"]` before proceeding.

For title handling, the implementation must preserve the existing final state of the normal goods form:

1. if the AB page title carries through into the goods form unchanged, no extra title write is needed after navigation
2. if the goods form title is blank or diverges from the intended value, OTC and RX paths must set the final goods-form title before continuing

This requirement is especially important for RX, because the current legacy RX path writes the title immediately before calling `fill_rx_basic_info(df)`.

## Proposed Code Shape

Add a small page-mode concept.

Example shape:

- `detect_category_page_mode()`
- `handle_legacy_otc_category(...)`
- `handle_legacy_rx_category(...)`
- `handle_ab_otc_category(...)`
- `handle_ab_rx_category(...)`
- shared helpers for AB pre-step and AB standard search input access

Alternatively, if smaller edits are cleaner in the file, keep public handler names the same and split them internally.

The important rule is that page-mode detection stays centralized and SKU / submit logic stays untouched.

The current pre-handler setup in `process_single_product()` must also be preserved for legacy compatibility. In particular:

1. the existing `beast-core-tab-top` detection and `cate_tree_tab` click remain part of the legacy-page initialization path
2. `self.container_v` must continue to be set correctly before any legacy OTC standard-product locators are used

The refactor should therefore separate two concerns clearly:

1. page initialization after loading `/goods/category`
2. page-mode-specific category entry

Legacy OTC must keep working with the current `v2` / `v3` locator branching.

## Error Handling

Add explicit user-facing `self.error_message` values for new failure points:

1. unsupported category page layout
2. AB page did not expose recommendation and standard-product area in time
3. AB page failed to transition into the goods form after clicking next step

Existing standard-product mismatch messages should remain unchanged to avoid changing operator expectations.

## Testing Strategy

Add focused tests around layout detection and dispatch behavior.

Recommended unit-test scope:

1. detection returns AB mode when AB markers exist
2. detection returns legacy mode when legacy marker exists
3. detection prefers AB mode over legacy wait assumptions
4. `process_single_product()` no longer hard-fails only because `cate-container` is absent
5. legacy OTC initialization still preserves the `v2` / `v3` path selection needed by `category-search-standard-{self.container_v}` locators

Because this module is UI-heavy, tests should target deterministic logic and dispatch structure rather than full Selenium behavior.

## Risk Analysis

### Primary risk

The current handlers mix page-entry logic and downstream business logic. Splitting them incorrectly could break legacy stores.

### Mitigation

1. keep downstream SKU / shipping / submit logic unchanged
2. keep OTC and RX matching logic unchanged except for input locator abstraction
3. isolate new behavior to the category-entry step
4. add tests for page-mode detection and dispatch

## Implementation Plan Summary

Implementation should proceed in this order:

1. add failing tests for page-mode detection and dispatch expectations
2. add page-mode detection helper
3. refactor legacy OTC / RX handlers just enough to preserve old behavior
4. add AB page pre-step helper
5. add AB OTC / RX entry handlers
6. verify legacy and AB dispatch paths with tests

## Notes

This design intentionally does not commit to reading or switching recommendation cards on the AB page. The selected recommendation is treated as platform-owned state and is accepted as-is, per user instruction.
