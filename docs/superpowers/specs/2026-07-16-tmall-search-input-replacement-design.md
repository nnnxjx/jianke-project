# Tmall Search Input Replacement Design

## Goal

Fix `tmall_sale` category fallback searches so the product-name-and-specification query replaces the previous barcode instead of being appended to it.

## Root Cause

`TmallShelve._submit_category_search` currently calls Selenium `element.clear()` and then `send_keys(text)`. The Tmall search field is a React-controlled input. In the observed page, `clear()` does not synchronize React's stored value, so typing the fallback query appends it to the existing barcode.

## Behavior

For every category search submission:

1. Locate the current category search input.
2. Focus the input by clicking it.
3. Send `Ctrl+A` to select its complete current value.
4. Send the requested search text directly. The selected content is replaced by this text.
5. Continue with the existing search-button click and result-lifecycle wait.

Remove the existing `clear()` call. Do not call `clear()`, send a separate `Delete` key, use a JavaScript value setter, or synthesize `input`/`change` events.

This applies to both the initial barcode search and the fallback product-name-and-specification search. It is harmless when the input is already empty and ensures the second search cannot retain the barcode.

## Failure Handling

Existing Selenium exceptions continue to propagate to the current caller and are handled by the existing category-search failure path. This change does not add retries, alternative input mechanisms, or fuzzy behavior.

## Testing

Extend the existing Tmall category-search boundary test with a controlled fake input preloaded with a barcode. The fake models `Ctrl+A` as selecting the complete current value and normal typing as replacing the selection or appending when there is no selection. The test must first fail against the current implementation by observing `barcode + fallback query`, then pass after the change by observing only the fallback query.

Assert the exact input interaction sequence: one click, `send_keys(Keys.CONTROL + "a")`, then `send_keys(fallback_query)`. Also assert `clear_calls == 0` and that no `Keys.DELETE` is sent.

Keep all existing normalization, result-lifecycle, barcode branching, and strict candidate-selection tests green.

## Acceptance Criteria

- A fallback search replaces the existing barcode with exactly `商品名称 + 规格`.
- The implementation sends `Ctrl+A` immediately before the requested search text.
- The implementation does not call `clear()`.
- No `Delete` key or JavaScript value mutation is used.
- Existing category-search and normalization behavior remains unchanged.
