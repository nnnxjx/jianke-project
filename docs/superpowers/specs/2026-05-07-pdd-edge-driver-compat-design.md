# PDD Edge Driver Compatibility Design

## Background

`pdd_sale` currently resolves Chrome drivers dynamically by browser major version, local cache, and online fallback. The Edge path does not. `src/common/utils/driver.py` still hard-codes `resources/msedgedriver140.exe`, which means `pdd_sale_edge` breaks as soon as local Edge moves away from that bundled version.

## Goal

Make Edge driver resolution follow the same compatibility model already used for Chrome: detect the installed browser version, prefer bundled or cached matching drivers, and download the exact matching Edge driver online when necessary.

## Non-Goals

1. Do not redesign Chrome driver resolution.
2. Do not change `pdd_sale` flow logic outside browser startup.
3. Do not add broad packaging changes for every Edge driver version.

## Approaches Considered

### 1. Dynamic runtime resolution with local cache and official download

Resolve the installed Edge version at startup, try bundled and cached `msedgedriver{major}.exe`, then download the matching driver from the official Microsoft Edge WebDriver distribution when absent.

Pros:

1. Matches the working Chrome compatibility strategy.
2. Supports upgraded browsers without repackaging every version.
3. Keeps packaged builds usable offline after the first successful download.

Cons:

1. First run for a new version depends on network access.
2. Requires version and archive parsing logic for Edge.

### 2. Keep bundling a growing set of fixed Edge drivers

Pros:

1. No runtime download required.

Cons:

1. Ongoing maintenance burden.
2. Still fails when browser upgrades beyond bundled versions.

### 3. Rely entirely on Selenium-managed driver discovery

Pros:

1. Less local code.

Cons:

1. Behavior under the current packaged runtime is less explicit.
2. Harder to align with the existing Chrome fallback model already in this repo.

## Chosen Design

Use approach 1.

## Design Details

1. Add `_get_browser_full_version(exe_path)` to retrieve the full Windows product version for `msedge.exe` when online download is required.
2. Add `_download_edgedriver_from_official_source(version, arch, target_path)` to fetch the official Edge driver zip for the exact browser version and extract `msedgedriver.exe`.
3. Add `_get_edgedriver_path(browser_exe_path)` with this resolution order:
   - `resources/msedgedriver{major}.exe`
   - `drivers/msedgedriver{major}.exe`
   - official online download using the full browser version
4. Keep the existing architecture validation step so cached or downloaded drivers still match the local Windows architecture.
5. Update `edge_detection()` to use `_get_edgedriver_path(edge_path)` instead of the fixed `msedgedriver140.exe` resource.

## Testing

Add focused tests that verify:

1. bundled resource is preferred for matching Edge major versions
2. local cached driver is used when no bundled resource exists
3. official download URL is built from the exact Edge version and architecture
4. download failures surface a clear `msedgedriver v{major}` error
5. `edge_detection()` no longer references `msedgedriver140.exe`
