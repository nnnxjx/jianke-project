# Kuaishou Sale OTC Flow Design

## Context

`src/kuaishou_sale/main_selenium.py` currently implements a single product creation flow that matches the existing RX behavior. The new requirement is to support OTC products in the same script while preserving the current RX path.

The OTC flow differs from RX in a few targeted places:

- flow type must be inferred from the standard product search result row before opening the creation page
- the first page uses recommended standard images instead of relying on prefilled main images
- OTC requires a title suffix based only on `商品规格`
- the product info page uses a different storage option and may need to fill `有效期`
- OTC must upload three additional image-based fields from the product's first main image
- SKU, pricing, stock, merchant SKU, submit, and post-submit validation stay shared with RX

## Goals

- add OTC support to `kuaishou_sale` with the smallest safe change set
- keep existing RX behavior unchanged unless a bug fix is required for OTC support
- reuse current waiting, modal handling, and error reporting patterns
- keep OTC-only logic isolated enough that future OTC changes do not spread through the RX path

## Non-Goals

- no refactor of the whole Kuaishou flow into a new framework
- no changes to SKU, pricing, inventory, or submit behavior beyond what OTC needs
- no changes to Excel schema for explicit RX/OTC flags

## Approach Options

### Option 1: Lightweight branching inside the current flow

Detect `otc` vs `rx` from the matched search result row, then branch only at the OTC-specific steps while keeping the rest of the pipeline shared.

Pros:

- smallest diff against the existing script
- easiest to reuse current helpers for waiting, modal handling, and submission
- lowest regression risk for RX

Cons:

- `main_selenium.py` grows a few more helper methods
- `detail()` becomes a dispatcher instead of a straight-line flow

### Option 2: Separate RX and OTC detail handlers

Split the detail page logic into two larger flows and call one after search result classification.

Pros:

- clean visual separation between RX and OTC
- better if OTC diverges a lot more later

Cons:

- duplicates too much shared logic for the current requirement size
- larger refactor than needed today

### Option 3: Configuration-driven flow steps

Represent flow differences as config and run a generic pipeline.

Pros:

- flexible if many product types are added later

Cons:

- too heavy for the current codebase and change scope
- adds abstraction before the pattern is stable

## Recommended Approach

Use Option 1.

The OTC differences are real but localized. A small dispatcher plus targeted helper methods keeps the code easy to review and preserves current RX behavior.

## Flow Design

### 1. Search Result Classification

After searching standard products, the script must first identify one concrete target row before any flow classification or `新建商品` click.

Row matching rule:

- inspect all visible rows under `//tbody[@class="kwaishop-tianhe-standard-pc-table-tbody"]/tr`
- use column 1 text as the primary match signal
- keep rows whose column 1 text contains the current row's `批准文号`
- if no rows match, fail with the current product mismatch error
- if exactly one row matches, that row is the target row
- if multiple rows match, choose the first matching row to preserve the current top-result behavior

Once the target row is chosen, read that same row's `类目名称` column before clicking `新建商品`.

Classification rule:

- if the category text contains `OTC(非处方药)`, treat the product as `otc`
- otherwise treat it as `rx`

This classification happens per matched search result row, not from Excel input. The same target row is also the row whose `新建商品` button is clicked.

### 2. Detail Flow Dispatcher

`detail()` will become a thin coordinator:

- shared page initialization and error checks
- OTC-specific first-page logic when `flow_type == "otc"`
- current RX first-page logic when `flow_type == "rx"`
- shared transition into the product info page
- OTC-specific product info logic when `flow_type == "otc"`
- current shared SKU, price, stock, merchant SKU, submit, and validation logic

### 3. OTC First Page Behavior

On the first page after `新建商品`:

1. Locate the `商品主图` section.
2. Find the `标品主图推荐` thumbnails under that section.
3. Click each recommended thumbnail in order.
4. After each click, call the existing `wait_after_ui_action()` to keep the current randomized pacing.
5. Record the main image state before the loop and verify the post-click state is valid: the main image area must contain at least one uploaded image after the loop, and the resulting image state should differ from the pre-click state when a pre-click state was present.
6. Fill `商品标题` according to whether the page renders a fixed title prefix.
7. Click `下一步，完善商品信息`.
8. Reuse the current modal flow unchanged:
   - `已有草稿`
   - `请确认商品创建方式`
   - `知道了`

Title rules:

- locate the `商品标题` control first, then detect whether it contains a fixed prefix block like `ItemTitle-prefixItem`
- if a fixed prefix exists, treat that prefix as immutable standard information and enter only `str(row["商品规格"]).strip()` into the editable input
- if no fixed prefix exists, build the title from Excel fields in this order: `品牌 + 通用名 + 商品规格`
- trim each source value and treat empty strings or `nan` as missing
- when no fixed prefix exists, fail with a dedicated OTC title error if `品牌` or `通用名` is missing
- fail with a dedicated OTC title error if `商品规格` is missing in either case
- clear any editable existing text before entering the OTC title text

Failure conditions:

- recommended thumbnails not found
- thumbnails clicked but the main image area is still empty or unchanged from the pre-click state
- title input not found or not writable
- next-step button or required modals cannot be handled

### 4. RX First Page Behavior

RX keeps the current behavior:

- rely on the existing main image check
- do not click OTC recommended images
- do not fill the OTC title rule

### 5. OTC Product Info Behavior

After the standard confirmation modal is accepted and the product info page is open:

#### Storage

- read current `贮藏`
- if it already has a value, keep it
- if empty, select `常温(室温)保存（指0℃～30℃）`

#### Validity Period

- inspect the current `有效期` value
- if the value is empty, fill `36`
- if the field is already prefilled, including a read-only `36`, treat it as valid and leave it unchanged

#### Existing Shared Required Field

OTC still keeps the current shared `剩余有效期` behavior.

- continue selecting `超过6个月` the same way the current RX path does
- `有效期` is an additional OTC-specific requirement, not a replacement for `剩余有效期`

#### Qualification Images

Fetch product data through `service.getProduct(product_id)` and derive the first main image from:

- `product = service.getProduct(product_id)`
- `images = product["images"]`
- `item_imgs = base.getItemImages(images)`
- use only `item_imgs[0]` as the remote image URL
- convert that URL into a local file path through `base.downloadImgByUrl(...)` before sending it to any upload input
- use a product-scoped unique local filename, for example one derived from `product_id`, so cached basename collisions do not upload stale images

That same first image is uploaded to:

- `产品说明书`
- `药品注册证书`
- `商品详情图`

Each upload field should be handled independently so the error message identifies which field failed.

Field interaction rules:

- `产品说明书`: use the label-anchored upload widget in that field's control area, choose the local upload entry if a popover appears, send the local file path to that field's file input, and verify a preview image appears in the same field
- `药品注册证书`: follow the same local-upload pattern, but keep a field-specific locator and success check scoped to the certificate field's control area
- `商品详情图`: use the detail-image uploader under `商品详情图`, upload only the same first local image once, and verify the uploaded detail image count becomes `1`

### 6. Shared Tail Flow

The following remain shared between RX and OTC:

- package type creation
- stock filling
- price filling
- merchant SKU filling
- submit for review
- post-submit page-level required-field error detection

## Proposed Method Changes

Keep edits localized to `src/kuaishou_sale/main_selenium.py`.

Expected new or updated helpers:

- `find_target_result_row(...)`
- `detect_flow_type_from_result_row(...)`
- `handle_otc_first_page(row)`
- `click_otc_recommended_main_images()`
- `fill_otc_title(row)`
- `fill_otc_required_attributes(product_id)`
- `get_product_first_image(product_id)`
- `upload_single_image_field(label, image_path)`
- `upload_otc_detail_image(image_path)`

Existing methods likely updated:

- `shelve(...)` to detect flow type before opening the creation page
- `detail(...)` to dispatch RX vs OTC behavior
- `fill_required_attributes(...)` or a new OTC-specific variant for storage and validity logic

The implementation should prefer a few focused helpers over a broad refactor.

## Locator Strategy

Prefer stable visible text and the current file's label-to-control traversal style.

Primary anchors:

- `商品主图`
- `标品主图推荐`
- `商品标题`
- `下一步，完善商品信息`
- `贮藏`
- `有效期`
- `产品说明书`
- `药品注册证书`
- `商品详情图`

Avoid dynamic ids where possible. Use label text plus adjacent control regions instead of class names alone unless no other stable anchor exists.

## Error Handling

Continue using `set_error(...)` and keep messages specific to the failing OTC step.

New OTC-oriented error cases should include:

- failed to identify flow type from the matched row
- recommended main images missing
- recommended images clicked but the main image area is still empty or unchanged from the pre-click state
- OTC title fill failed
- storage option not found or not selectable
- validity period empty and could not be filled
- product API returned no usable first image
- `产品说明书` upload failed
- `药品注册证书` upload failed
- `商品详情图` upload failed

## Testing Strategy

Add unit coverage in the existing Kuaishou test files rather than introducing browser-heavy integration tests.

Key cases:

- detect `otc` from a search result row whose category contains `OTC(非处方药)`
- fall back to `rx` when the category does not contain OTC text
- OTC recommended image loop clicks all found thumbnails and waits after each click
- OTC title uses only `商品规格`
- OTC storage selection uses `常温(室温)保存（指0℃～30℃）`
- OTC validity fills `36` only when empty and still runs the shared `剩余有效期=超过6个月` selection
- product first image extraction fails clearly when API data is missing
- OTC upload helpers report the correct field when upload fails
- OTC target row selection is stable when multiple search rows contain the same `批准文号`
- existing RX-oriented tests continue to pass unchanged

## Risks And Mitigations

### Risk: Kuaishou DOM changes in upload widgets

Mitigation:

- anchor locators by label text and local container structure
- keep upload logic field-specific so failures are easy to diagnose

### Risk: Recommended image click does not immediately materialize in the main image list

Mitigation:

- wait after each click using the existing randomized wait helper
- re-check that the main image area is non-empty after the loop and differs from the pre-click state when a pre-click state existed

### Risk: `有效期` may be editable in some cases and read-only in others

Mitigation:

- read current value first
- only try to write when empty
- accept prefilled values as valid

### Risk: Product API image format may vary

Mitigation:

- reuse the existing `service.getProduct` and `base.getItemImages` pattern already present in comments
- validate that at least one local image path is produced before upload begins

## Rollout Notes

- no Excel schema change is needed
- OTC support is inferred entirely from the matched standard product row
- implementation should preserve all current RX paths by default unless the row explicitly classifies as OTC

## Open Assumptions

- the matched row used for `新建商品` is the same row whose category determines OTC vs RX
- the first image from `base.getItemImages(...)` is acceptable for `产品说明书`、`药品注册证书`、`商品详情图`
- SKU, pricing, stock, submit, and final validation are identical between RX and OTC for the current requirement
