# Public Discovery beta: v0.1.5-discovery.1

This opt-in version is separate from the Community beta. Switching to Discovery may remove Community-only entities and functions until the branches are combined. It does not add feeder controls or identify feeder property names.

## Install

1. In HACS, open AigoSmart HA, choose **Redownload**, and select **v0.1.5-discovery.1** in the version selector when available (enable prereleases if your HACS version offers that option). Confirm the download. HACS menus can vary by version.
2. Alternatively, download `aigosmart-ha-0.1.5-discovery.1.zip` from the [public release](https://github.com/lovicub/aigosmart-ha/releases/tag/v0.1.5-discovery.1). Extract it into your Home Assistant configuration directory so the integration files are under `custom_components/aigosmart/`, including its `frontend/` folder. Replace the previous integration files with the release contents.
3. Restart Home Assistant. Sign in only through the normal Home Assistant integration login if needed. No one should ask you to send credentials.

## Run and share diagnostics

1. In Home Assistant, open **Settings → Devices & services → AigoSmart HA**, open the device and find the diagnostic button **Discover account devices**. Show disabled entities if needed, enable the button in its entity settings, then press it.
2. Wait for the scan to finish. From the AigoSmart integration's menu, choose **Download diagnostics** (wording may vary by Home Assistant version).
3. Open and REVIEW the downloaded file before sharing it publicly. Remove anything you do not want to share.

The button makes a read-only scan of up to 20 account devices and reads their TSL capability descriptions. It sends no device commands or feeding controls. The diagnostic scan reports capability counts only, not names or identifiers; it cannot identify feeder property names or enable feeder control. Results can be partial if some reads fail, and accounts with more than 20 devices are not fully scanned. The rest of the diagnostics contains session status and timing information, so review the entire export.

## Roll back

In HACS, choose **Redownload** and select stable **v0.1.4**, or replace the integration directory with the stable v0.1.4 release files. Restart Home Assistant. If you switched from the Community beta, returning to stable does not restore its beta-only features.
