# PDD Edge Driver Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `pdd_sale_edge` resolve and download matching Edge drivers by installed browser version instead of depending on a fixed bundled `msedgedriver140.exe`.

**Architecture:** Extend `src/common/utils/driver.py` with Edge-specific version and download helpers that mirror the existing Chrome compatibility flow. Keep the runtime change isolated to driver resolution and lock it in with focused pytest coverage.

**Tech Stack:** Python, pytest, Selenium, requests, `apply_patch`

---

## File Map

- Modify: `src/common/utils/driver.py`
  - add Edge version lookup and official download helpers
  - add dynamic `msedgedriver` path resolution
  - switch `edge_detection()` away from the fixed resource path
- Create: `tests/test_driver_edge_compat.py`
  - cover resource preference, cache preference, download URL generation, and clear failure reporting
- Modify: `tests/test_pdd_sale_build_config.py`
  - add a regression check that `edge_detection()` uses dynamic driver resolution

### Task 1: Add Failing Edge Compatibility Tests

**Files:**
- Create: `tests/test_driver_edge_compat.py`
- Modify: `tests/test_pdd_sale_build_config.py`

- [ ] **Step 1: Write the failing tests**
- [ ] **Step 2: Run the focused tests and confirm they fail because Edge helper functions do not exist yet**
- [ ] **Step 3: Implement the minimal Edge helper and wiring changes in `src/common/utils/driver.py`**
- [ ] **Step 4: Re-run the focused tests and confirm they pass**
- [ ] **Step 5: Record any unrelated pre-existing test failures separately instead of folding them into this change**
