# Color-cache recovery fork

This fork follows upstream stable releases, starting from **2026.12.0**, and carries one small driver change. It does not carry the historical Tree mode-selection or gateway-lock patches. Its code and tests contain no household credentials or device identifiers.

## Change from upstream

In `custom_components/tuya_local/light.py`, `TuyaLocalLight.async_turn_on` can construct a complete new packed color when the current packed color is missing or malformed. It requires both `hs_color` and `brightness`, and every packed field must be computable from the request. Otherwise it raises `HomeAssistantError` before any device write. Existing valid-cache behavior is unchanged.

This addresses the recovery gap left by upstream [make-all/tuya-local#6322](https://github.com/make-all/tuya-local/issues/6322). Upstream catches malformed RGB data but skips new color writes when current color is unknown. The issue's closed status does not establish that complete-request recovery works.

## Test layers

| Layer | Contract |
| --- | --- |
| Packed data and driver | Missing, empty and wrong-length color; six RGB orders, HSV and combined RGB/HSV; incomplete requests and unknown fields; valid extra fields retained. |
| Actual device profiles | Real `zigbee_smart_bulb.yaml` and `rgbcw_lightbulb.yaml` codecs, scaling, On/Off behavior and preservation of white settings; cached partial requests and effect-only commands. |
| Home Assistant services/state | Real HA light service dispatch and state publication with a mocked transport. Recovery from Off, reported color/brightness, switching to white and subsequent Off. |
| Negative control | Remove only the recovery guard in an isolated test run. Every selected recovery case must fail with an assertion, not a setup error, at all three levels. Restore the driver afterward. |
| Upstream regression | Full upstream suite, plus lint, import order and formatting for files this fork adds. |
| Physical acceptance | Separate owner-observed check after an explicitly approved installation and HA restart. Offline tests cannot acknowledge an IR command or prove bulb behavior. |

Python 3.14 and Linux are needed for the full HA test environment. Do not stub Linux-only HA dependencies to claim full Windows validation. CI uses Ubuntu and runs the focused contracts, negative control and full suite on every Python change.

The fork retains `uv.lock` and runs the test gate with `--locked`. `pyproject.toml` and `.gitignore` match upstream; `uv.lock` stays tracked even though upstream ignores it, so stage it with `git add -f`. The release workflow runs `uv lock` after each merge, which picks up upstream's changed requirements and otherwise keeps existing versions. If a new test dependency breaks the harness before tests execute, compare its version with the matching HA manifest. These are test-environment changes, not changes to the integration's runtime requirements.

```bash
uv run --locked pytest tests/test_light_color_recovery.py tests/test_light.py
uv run --locked python util/check_color_recovery_regression.py
uv run --locked pytest
uv run ruff check .
uv run ruff check --select I .
uv run ruff format --check .
uv run yamllint custom_components/tuya_local/devices
```

Run the negative control only in a disposable checkout without concurrent edits. It temporarily changes `light.py`, restores it on normal completion or failure, and refuses to overwrite an unexpected edit. A process kill or machine crash can leave the mutation on disk: inspect Git's diff before continuing. Never run it in an installed HA configuration.

## Future upstream merges

The normal Windows entry point lives in `mike-mo/home-assistant-config`: run `.\tools\Update-TuyaLocal.ps1`. It discovers a published stable release and dispatches this fork's `color-release.yml` workflow with the resolved upstream commit, expected maintained head and unique receipt ID. No local Linux environment or manual merge is needed.

The workflow merges into an isolated candidate, verifies that the recovery guard is the only production-code difference, runs all test and lint gates, uploads a qualified driver/receipt and promotes only the exact passing candidate. `util/merge_color_release.py` always keeps this fork's `.github/workflows` directory, including discarding workflow files upstream adds: those never reach HA, and the Actions token cannot push workflow edits. A conflict in any other file stops the job. The dependency lock is refreshed automatically and must still pass every gate. Style checks cover only files this fork adds, because upstream releases can contain harmless style errors. Unexpected patch changes, failed gates and concurrent branch changes are also refused. The Windows script waits for success and verifies provenance before any HA access, then prompts through full backup, official update, exact-runtime patching, guarded restart and visual acceptance. HA retains its official update source. Resume uses saved attempt markers instead of blindly repeating writes.

The following commands are for manual development when the automated gate needs a reviewed correction, not the normal update procedure.

Keep upstream `main` separate from the patched `color-cache-recovery` branch. Fetch an explicit upstream release tag into a temporary candidate branch, merge without preferring either side on conflicts outside `.github/workflows`, refresh the lock, and run every gate above. A clean textual merge alone is not acceptance.

```bash
git remote add upstream https://github.com/make-all/tuya-local.git
git fetch upstream --tags
git switch color-cache-recovery
git switch -c candidate-RELEASE
python util/merge_color_release.py $(git rev-parse 'RELEASE^{commit}')
uv lock && git add -f uv.lock
git commit
```

Replace `RELEASE` with the selected upstream tag and choose a new candidate branch name. Add the upstream remote only once. Stop on conflicts. Do not use `-X ours`, reset away changes, or bypass failing tests. After successful gates, review `git diff RELEASE -- custom_components/tuya_local` to confirm that only the intended driver change remains. Review upstream dependency, profile and command-order changes separately.

The negative control is intentionally behavioral: it checks whether the tests still detect loss of recovery after a merge, rather than pinning the entire old driver. If upstream removes or replaces the guard, the control stops for review. If upstream fixes recovery itself, demonstrate that the contracts pass on unmodified upstream before dropping our patch.

The fork does not publish replacement integration packages or change HA's update source. The guided updater installs the official release and applies only its qualified color driver, preserving configuration and entity identities. Do not install two integrations with the same `tuya_local` domain. Physical acceptance remains separate from passing CI.
