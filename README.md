# Dota 2 PRO Assistant 5.1.0-beta.1

Windows desktop companion for Dota 2. Source archive: `Dota2PROAssistant_5.1.0-beta.1_LocalEngine.zip`.

## Build

1. Place the source archive in the repository root.
2. Open **Actions → Build Windows EXE and installer → Run workflow**.
3. Download the Windows artifact after the workflow completes successfully.

The workflow extracts the source archive, runs tests, checks for forbidden remote-statistics dependencies and builds the Windows EXE, installer and Overwolf package.

## Data policy

No third-party match-statistics aggregator or remote match/profile endpoint is used. Live game data comes from local Dota 2 GSI and permitted Overwolf GEP events. Hero/item catalogs are loaded from local Dota 2 resources/VPK or user-provided JSON. Historical analytics require user-imported JSON files.

See `README_RU.md` and `data/README_RU.md` inside the source archive for details.
