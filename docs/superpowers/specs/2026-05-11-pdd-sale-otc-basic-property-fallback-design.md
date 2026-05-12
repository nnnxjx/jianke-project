# PDD Sale OTC Basic Property Fallback Design

## Background

`src/pdd_sale/base_flow.py` already fills part of the OTC goods basic information after the category page succeeds.
Current behavior mainly handles:

1. `药品名称`
2. `用法`
3. `剩余保质期`
4. `到期日期`

The new requirement is to add fallback filling rules for several OTC basic property fields when the page field is empty.

The source of fallback data is the existing `getProduct()` response that is already loaded earlier in the flow.

## Goals

1. only fill the target field when the page field is empty
2. reuse existing `getProduct()` data instead of introducing new API requests
3. keep the current OTC flow shape unchanged outside of the basic property fill step
4. keep existing manually provided or prefilled values intact

## Non-Goals

1. do not redesign the OTC flow structure
2. do not change RX basic property behavior
3. do not replace existing `用法` handling unless needed for this fallback work
4. do not add new external services or config

## Approaches Considered

### 1. Inline fallback logic inside `fill_otc_basic_info()`

Keep the current integration point and add the new empty-check and fallback rules directly where OTC basic properties are filled.

Pros:

- smallest code change
- stays close to existing property-fill logic
- lowest risk of affecting other flow steps

Cons:

- makes the method longer

### 2. Extract a dedicated OTC fallback helper

Move the new rules into a new helper and call it from `fill_otc_basic_info()`.

Pros:

- cleaner structure for future rules

Cons:

- larger change than needed for the current scope
- adds a new layer for a small rule set

### 3. Introduce a generic property mapping layer

Build a reusable mapping-driven property filler for all field types.

Pros:

- most extensible long term

Cons:

- too large for this requirement
- higher risk of changing unrelated behavior

## Chosen Design

Use approach 1.

Add the new fallback rules directly to the existing OTC basic property fill path in `fill_otc_basic_info()` and keep the change as small as possible.

## Field Rules

### 1. 生产企业

If the page field `生产企业` is empty, fill it from `product.manufacturer` in the existing `getProduct()` response.

If `manufacturer` is empty or missing, leave the field unchanged.

### 2. 有效期

If the page field `有效期` is empty, derive its value from `product.massDate`.

For this field, treat the control as empty only when the numeric input is empty.

If the numeric input is empty, refill both the numeric value and the unit together from `massDate`.

`massDate` is a number of days.

Rules:

1. if `massDate <= 30`, fill the numeric value and select unit `天`
2. if `massDate > 30`, divide by `30`, use Python `round(mass_date / 30)` semantics, then fill that integer result and select unit `月`

If the rounded month result is less than `1`, clamp it to `1` before filling.

If `massDate` is empty, missing, or cannot be parsed into a number, leave the field unchanged.

### 3. 使用剂量

If the page field `使用剂量` is empty, fill it from `product.dosage`.

This is independent from the existing `用法` dropdown handling. The current `用法` selection behavior should remain in place.

If `dosage` is empty or missing, leave the field unchanged.

### 4. 药品分类

If the page field `药品分类` is empty, infer it from Excel `批准文号`.

The `批准文号` source for this rule is the Excel row value `df["批准文号"]`, not the product API payload.

Normalize the approval text to uppercase before matching.

Rules:

1. if the approval text contains `Z`, use `中药`
2. if the approval text contains `H`, use `化药`
3. if the approval text contains `S`, use `生物制品`
4. if none of the above matches, default to `中药`

If multiple markers are present, apply the rules in the order above and stop at the first match.

This requirement prefers a deterministic fallback over leaving the field blank.

## Data Flow

The OTC handlers already fetch `productData` before the goods form step.
Implementation should keep that behavior and pass the extra fallback fields needed by `fill_otc_basic_info()`:

1. `manufacturer`
2. `massDate`
3. `dosage`
4. Excel `批准文号`

No additional network request is needed.

## Code Shape

Keep `fill_otc_basic_info()` as the integration point.

Expected minimal code changes:

1. extend the arguments passed into `fill_otc_basic_info()` so it can evaluate the new fallback rules
2. add small helpers only if a field needs special handling, such as approval-number classification or effective-period conversion
3. reuse existing label-based property lookup helpers where possible

## Error Handling

The new rules should be best-effort field filling, not hard blockers.

If one fallback source value is empty or unparsable:

1. skip that field
2. continue with the rest of the OTC flow

The requirement is to improve fill coverage, not to fail uploads when fallback data is unavailable.

## Testing Strategy

Add focused regression tests for deterministic logic and code-shape integration.

Recommended coverage:

1. helper or code path exists for effective-period conversion from `massDate`
2. `massDate <= 30` maps to day-based effective period
3. `massDate > 30` maps to rounded month-based effective period
4. approval-number classification maps `Z`, `H`, and `S` correctly
5. approval-number classification defaults to `中药` when no marker exists
6. OTC basic info flow includes labels or hooks for `生产企业`, `有效期`, `使用剂量`, and `药品分类`

UI-heavy dropdown interaction can stay lightly tested if existing test style is mostly source-level regression.

## Risks And Mitigation

### Risk

Some shops or categories may not render one or more of these fields.

### Mitigation

Use the existing label-based lookup pattern and only fill a field when its input exists.

### Risk

`product.massDate` may arrive as empty text, missing data, or non-integer text.

### Mitigation

Parse defensively and skip filling `有效期` when parsing fails.

### Risk

The `用法` dropdown and `使用剂量` text field may coexist with similar meaning.

### Mitigation

Keep the current `用法` behavior unchanged and only add `使用剂量` when that exact label exists and is empty.

## Implementation Summary

Implementation should proceed in this order:

1. add failing tests for effective-period and approval-number classification logic
2. update OTC handlers to pass the needed fallback data into `fill_otc_basic_info()`
3. add the new empty-check fallback fills for `生产企业`, `有效期`, `使用剂量`, and `药品分类`
4. run focused tests and then broader relevant tests
