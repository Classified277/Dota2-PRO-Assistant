# Beta 5 Overwolf bridge

The integrated beta.5 source package includes:
- overwolf_bridge.py — bounded loopback-only HTTP bridge on 127.0.0.1:3011/events.
- tests/test_overwolf_bridge.py — transport tests.
- overwolf-prototype/ — Overwolf Native app, manifest, event forwarding and status UI.
- app.py starts/stops the bridge and displays received GEP event names in the Qt status bar.

The GSI receiver remains on 127.0.0.1:3000. GEP data is not fed into the GSI parser until real event payloads are validated.
