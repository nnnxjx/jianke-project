# Tmall Sale Normalized Search Fallback Design

## Goal

Extend `src/tmall_sale/main.py` so product publishing can recover when a barcode search returns no standard product or returns a standard-product block that cannot be selected. The fallback searches by product name and specification, normalizes the source title and each result title through the internal drug normalization API, selects the first strict match, and continues through the existing detail-page workflow.

## Scope

This change affects only the category search performed by `TmallShelve.search`. It does not change detail-page field entry, image upload, submission, Excel persistence, or retry behavior outside category search.

## Inputs

The existing Excel row supplies:

- `条码`: primary search text.
- `商品名称`: fallback product-name text.
- `规格`: fallback specification text.

The fallback query is the non-empty values of `商品名称` and `规格`, converted to strings, trimmed, and joined with one space.

## Page States

After every submitted query, the flow waits for the search result container and for loading to settle before inspecting the result.

The barcode result is usable when all of the following are true:

- A `sell-component-general-category-result-spu` block exists.
- Its result item does not contain the `readonly` class.
- The footer's `确认，下一步` button becomes enabled within a finite wait.

When the barcode result is usable, the script clicks `确认，下一步` and returns to the existing workflow without calling the normalization API.

The fallback runs when either:

- No `sell-component-general-category-result-spu` block exists, including the `暂无内容` state.
- The SPU result item contains the `readonly` class and therefore cannot be selected.
- The SPU result is not marked `readonly`, but its `确认，下一步` button remains disabled after the finite wait. This state is treated as an unclickable product; the script does not attempt an uncertain SPU click before falling back.

## Fallback Search Flow

1. Clear the category search input completely.
2. Enter the fallback query composed from `商品名称` and `规格`.
3. Submit the search and wait for results.
4. Collect every `sell-component-general-category-product-card` under the standard-product result section.
5. Read each card's `card-title` text. Empty titles are ignored.
6. Normalize the source fallback query once.
7. Normalize candidate titles in their displayed order.
8. Select the first candidate whose normalized brand, common name, and specification strictly match the normalized source values.
9. Click that card's checkbox or selectable image area, wait until `确认，下一步` is enabled, then click it.
10. Return success so `single_handle` continues with the existing detail-page workflow.

The implementation must keep references to the card elements it collected so the selected title maps to the correct card even when several results are present.

## Normalization API

Use this endpoint:

```text
POST http://drug-api.internal.jianke.com/api/normalize
Content-Type: application/json

{"text": "<title>"}
```

Requests use a finite timeout. A successful response must be a JSON object containing a `data` object. The normalized fields used for matching are:

- Brand: extracted from the parenthesized portion of `data.trade_name`.
- Common name: `data.common_name`.
- Specification: `data.spec`.

Whitespace surrounding extracted values is removed. Parentheses may be either Chinese full-width `（）` or ASCII `()`. Brand extraction uses the last non-empty parenthesized portion because product names can contain other explanatory parentheses before the trade name. No fuzzy comparison, substring comparison, punctuation removal, or case folding is performed.

## Strict Matching

A source title and candidate title match only when:

- Both normalized brand values are non-empty and exactly equal.
- Both normalized `common_name` values are non-empty and exactly equal.
- Both normalized `spec` values are non-empty and exactly equal.

All three comparisons must pass. Partial matches are never selected. When multiple candidates strictly match, the first displayed candidate is selected.

## Error Handling

The category search returns failure and sets `self.error_message` to a specific Chinese message when:

- `商品名称` and `规格` cannot form a non-empty fallback query.
- The fallback search returns no titled standard-product cards.
- The normalization request times out, fails, returns non-JSON data, reports a non-success HTTP status, or lacks the expected `data` object.
- Source or candidate normalization lacks any field required for strict matching.
- No candidate strictly matches the source.
- The matched card cannot be selected or the next-step button does not become enabled.

API and browser errors are logged with enough context to identify whether the source or a candidate failed, but the automation does not select an unverified result and does not fall back to a category-only result.

## Code Structure

Keep browser orchestration in `TmallShelve.search` and small search helpers. Extract pure or dependency-light helpers for:

- Constructing the fallback query.
- Extracting a brand from `trade_name`.
- Parsing normalized response data into a comparable value object or tuple.
- Strictly comparing normalized values.
- Calling the normalization endpoint with an injectable HTTP requester or session so behavior can be tested without the internal network.

This keeps the matching contract testable without starting Chrome while preserving the existing class and script entry flow.

## Tests

Add focused pytest coverage for:

- Fallback query construction from `商品名称` and `规格`.
- Brand extraction from full-width and ASCII parentheses, including choosing the last non-empty group.
- Strict match success and rejection for each differing or empty field.
- Normalization response parsing and API error handling.
- A usable barcode result continuing without API calls.
- Barcode no-result triggering the name-and-specification fallback.
- A `readonly` barcode result triggering the same fallback.
- A non-`readonly` barcode result whose footer remains disabled triggering the same fallback after the wait timeout.
- Candidate iteration selecting the first strict match rather than the first displayed card.
- No exact match returning failure without clicking a card.
- Waiting for the footer button to become enabled before continuing.

Browser-facing tests use lightweight fake elements or mocks only at Selenium and HTTP boundaries. Pure matching tests exercise real helper code.

## Acceptance Criteria

- Existing usable barcode searches behave as before and reach the detail page.
- Barcode searches with no product or a `readonly` product retry exactly once with `商品名称 + 规格`.
- Only a candidate with exact normalized brand, common name, and specification is selected.
- Brand is derived from parentheses in `trade_name` for both source and candidate.
- The selected card is confirmed and the existing detail-page workflow continues unchanged.
- API failures and non-matches fail the current product explicitly without selecting an uncertain product.
