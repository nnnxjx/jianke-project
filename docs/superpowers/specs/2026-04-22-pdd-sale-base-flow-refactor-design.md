# PDD Sale Base Flow Refactor Design

## Background

`src/pdd_sale/main.py`, `src/pdd_sale/main_chrome.py`, and `src/pdd_sale/main_edge.py` originally carried the same publish logic with different browser startup behavior.

Recent changes were made in `main.py` first, which caused the three scripts to diverge. That divergence already created synchronization work when new AB-category logic and wait conditions were added.

The user requirement is to treat `main.py` as the canonical implementation, extract its shared flow into a reusable base, and reduce the browser-specific scripts to thin entry points whose only meaningful difference is browser startup.

## Goals

1. Make `main.py` the single source of truth for publish behavior.
2. Eliminate business-logic duplication across the three browser entry scripts.
3. Preserve existing runtime behavior from `main.py`, including:
   - legacy category page flow
   - AB category page flow
   - OTC and RX branching
   - SKU, shipping, and submit logic
4. Keep browser-specific scripts limited to browser initialization differences.

## Non-Goals

1. Do not redesign the publish workflow.
2. Do not add new browser behavior differences.
3. Do not refactor unrelated modules outside `src/pdd_sale` except tests that must follow the new structure.

## Current State

### Canonical logic

`src/pdd_sale/main.py` now contains the most up-to-date behavior, including:

- category page mode detection
- AB page preparation and readiness waits
- OTC and RX AB handlers
- newer OTC drug-name composition behavior
- the latest local waiting adjustments and temporary commented-out `server_verify(df)` call

### Divergence problem

`main_chrome.py` and `main_edge.py` still carry duplicated workflow code and can easily drift whenever `main.py` changes. Manual synchronization is already error-prone.

## Approaches Considered

### 1. Shared base class with thin browser entry subclasses

Create a shared base module containing all business logic. Each entry script defines a tiny subclass or wrapper that only creates the browser instance.

Pros:

- strongest guarantee that future workflow changes happen in one place
- cleanly matches the user requirement
- keeps browser differences explicit and isolated

Cons:

- requires moving a large class out of `main.py`
- test expectations must move with the canonical implementation

### 2. Shared helper module but keep three large classes

Move only some methods into a common utility module and keep separate `PDD_Sale` classes in each file.

Pros:

- slightly less movement up front

Cons:

- still leaves too much duplicated orchestration code
- drift risk remains high

### 3. Continue syncing manually from `main.py`

Pros:

- smallest immediate change

Cons:

- does not solve the real maintenance problem
- guaranteed future rework

## Chosen Design

Use approach 1: extract a shared base flow class and turn the browser-specific scripts into thin entry points.

## File Structure

### New shared module

- `src/pdd_sale/base_flow.py`

This file will contain the canonical flow implementation currently represented by `main.py`.

### Entry scripts

- `src/pdd_sale/main.py`
- `src/pdd_sale/main_chrome.py`
- `src/pdd_sale/main_edge.py`

These files become thin wrappers around the shared base class.

## Proposed Class Structure

### Base class

Introduce a shared class such as:

- `BasePDDSaleFlow`

Responsibilities:

1. initialize shared state
2. define all shared workflow methods
3. own the full publish logic currently in `main.py`
4. expose a constructor hook for browser creation

### Browser-specific subclasses

Each entry script defines a small subclass such as:

- `PDD_Sale(BasePDDSaleFlow)`

Its responsibility is limited to browser construction.

Example responsibility split:

- base class:
  - `start()`
  - `process_single_product()`
  - AB / legacy routing
  - OTC / RX handlers
  - upload / property / sku / submit helpers
- entry script subclass:
  - create browser via the chosen undriver/detection variant

## Browser Injection Strategy

The base class should not hardcode the browser type directly.

Recommended pattern:

1. base class constructor calls a protected factory method such as `_create_browser()`
2. each entry subclass overrides `_create_browser()`
3. base constructor then builds `self.driver = Driver(self.browser)` and initializes shared state

This keeps browser selection as the only meaningful variant across entry files.

## Source Of Truth Rule

The contents of `base_flow.py` must be copied from current `main.py`, not reconstructed from the older Chrome or Edge scripts.

That means `base_flow.py` includes the latest canonical behavior, including:

1. page mode detection
2. AB page waits
3. latest OTC drug-name handling
4. latest commented-out `server_verify(df)` behavior if that remains intentional at refactor time

After extraction, `main.py` should become a thin wrapper too. It should not continue carrying a separate copy of the full flow.

## Migration Plan

### Step 1: Extract without behavior changes

Move the canonical `PDD_Sale` workflow code from `main.py` into `base_flow.py` with minimal edits required for class renaming and browser factory abstraction.

### Step 2: Rewire `main.py`

Replace `main.py` implementation with a thin subclass that preserves current default browser startup behavior.

### Step 3: Rewire `main_chrome.py`

Replace the duplicated class with a thin subclass that only supplies Chrome-specific browser initialization.

### Step 4: Rewire `main_edge.py`

Replace the duplicated class with a thin subclass that only supplies Edge-specific browser initialization.

## Testing Impact

Current tests inspect `src/pdd_sale/main.py` directly for business-logic structure. After refactor, those assertions should move to `src/pdd_sale/base_flow.py` for shared workflow checks.

New structural tests should verify:

1. `base_flow.py` defines the canonical workflow helpers
2. `main.py`, `main_chrome.py`, and `main_edge.py` import and subclass or wrap the base flow
3. browser-specific files no longer contain duplicated business-flow definitions such as OTC / RX handlers and SKU orchestration methods

The existing packaging/build-related tests stay where they are unless the build entry path itself changes.

## Risks

### Risk 1: accidental behavior drift during extraction

Because a large class is moving files, small edits could alter runtime behavior.

Mitigation:

1. treat current `main.py` as a direct source copy
2. keep changes mostly mechanical during extraction
3. update tests to assert canonical helpers exist in `base_flow.py`

### Risk 2: import or entry-point breakage

The scripts may be used directly as runnable entry files.

Mitigation:

1. preserve `if __name__ == "__main__":` behavior in each entry script
2. preserve the public class name `PDD_Sale` in each script if external callers depend on it

### Risk 3: hidden browser-specific behavior in old files

`main_chrome.py` and `main_edge.py` may contain small local edits beyond browser startup.

Mitigation:

1. intentionally discard old duplicated business logic in those files
2. keep only browser creation differences
3. if a browser-specific workaround is truly needed, isolate it as an override instead of re-copying the workflow

## Design Constraints

1. Do not introduce a second canonical flow implementation.
2. Do not keep large shared methods duplicated in subclasses.
3. Preserve the class name `PDD_Sale` in entry scripts unless a concrete caller breakage analysis proves it unnecessary.
4. Keep the refactor focused on flow sharing, not general code cleanup.

## Expected End State

After the refactor:

- `base_flow.py` contains the shared publish workflow
- `main.py` contains only the default-browser entry subclass/wrapper
- `main_chrome.py` contains only the Chrome entry subclass/wrapper
- `main_edge.py` contains only the Edge entry subclass/wrapper
- future business logic changes happen once in the shared base flow

## Success Criteria

1. Changing publish behavior in the future requires editing only `base_flow.py` in normal cases.
2. The three entry scripts differ only in browser startup details and direct execution wiring.
3. Existing tests pass after being updated for the new canonical module location.
