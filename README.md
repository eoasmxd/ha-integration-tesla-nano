# Tesla Nano for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Home Assistant Version](https://img.shields.io/badge/Home%20Assistant-2024.4.0%2B-blue.svg)](https://www.home-assistant.io/)
[![Release](https://img.shields.io/github/v/release/eoasmxd/ha-integration-tesla-nano)](https://github.com/eoasmxd/ha-integration-tesla-nano/releases)

English | [简体中文](README.zh.md)

A simple, read-only Tesla integration for Home Assistant — connect directly to Tesla with no third-party servers or complex setup.

---

### Why Tesla Nano?

- **Direct Connection**: No third-party relay, developer account, public domain, or proxy required.
- **Read-Only Entities**: Focused on monitoring vehicle status.
- **Sleep-Friendly**: Automatically adjusts update frequency to avoid waking a sleeping car.

### Available Entities

Each vehicle provides ready-to-use Home Assistant entities in both English and Simplified Chinese:

| Category | Examples |
| :--- | :--- |
| **Battery & Charging** | Battery level, range, charging state, power, voltage, current, charge limit, time to full |
| **Climate** | Inside & outside temperature, target temperature, AC status, defrosters, seat & steering wheel heaters |
| **Driving & Location** | GPS location, speed, gear, power, odometer, navigation route |
| **Body & Safety** | Door lock, doors, trunks, windows, sentry mode, tire pressures & warnings, software version |
| **Control** | **Vehicle online / wake** switch |

### Installation

#### Option 1: Marketplace (Recommended)

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=eoasmxd&repository=ha-integration-tesla-nano&category=integration)

1. Go to **Settings -> Marketplace** and open **`⋮` -> Custom repositories**.
2. Add `https://github.com/eoasmxd/ha-integration-tesla-nano` as an **Integration**.
3. Search for **Tesla Nano** and click **Download**.

#### Option 2: Manual

1. Copy `custom_components/tesla_nano` to your Home Assistant `<config>/custom_components/tesla_nano/` folder.
2. Restart Home Assistant.

### Setup

1. Go to **Settings -> Devices & services -> Add integration** and search for **Tesla Nano**.
2. Choose your account region (**China Mainland** or **Global**).
3. Open the provided Tesla link in your browser and sign in. When it redirects to a blank / "Page Not Found" page, copy the full address from the browser and paste it back.
4. Select the vehicle(s) you want to add.

### Good to Know

- **Refresh Interval**: Defaults to **6 seconds** when driving or running climate, **60 seconds** when charging or during the 5-minute post-drive transition, **10 minutes** when idle, and waking every **60 minutes** while asleep. All four intervals can be customized in **Settings -> Devices & services -> Tesla Nano -> Configure** (set the wake interval to **0** to disable automatic wake-ups).
- **Keeping Your Login Active**: Your session renews automatically in the background. If Tesla ever signs you out, updates pause automatically and Home Assistant will prompt you to sign in again. You can also sign in again anytime via **`⋮` -> Reconfigure** without losing any entities or history.

---

## Links

- Repository: [eoasmxd/ha-integration-tesla-nano](https://github.com/eoasmxd/ha-integration-tesla-nano)
- Issues & Feedback: [GitHub Issues](https://github.com/eoasmxd/ha-integration-tesla-nano/issues)
