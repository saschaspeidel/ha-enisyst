# enisyst Wallbox Integration for Home Assistant (unoffical)
![logo](https://github.com/saschaspeidel/ha-enisyst/raw/main/logo.png)

> [!IMPORTANT]
> __Please note__, _that this integration is __not official__, nor is it supported by enisyst. I (saschaspeidel) am not affiliated with enisyst in any way. This integration is based on the eni.charge app and some reverse engineering_.

This custom integration connects Home Assistant to **enisyst** wallbox charging stations managed via [eniserv.de](https://eniserv.de).

## Features

- Automatic discovery of all assigned charging points for a given station ID
- Live sensor data for each charger (status, power, current, energy, mode, etc.)
- Background cookie refresh for the WordPress-based login
- Config Flow UI setup

## Installation via the Marketplace

Home Assistant 2026.11 and newer (the Marketplace replaces HACS):

1. Open **Settings → Marketplace → Add from link**
2. Enter `saschaspeidel/ha-enisyst`
3. Install **enisyst Wallbox**
4. Restart Home Assistant

Older Home Assistant versions: open HACS → ⋮ → Custom repositories, add `https://github.com/saschaspeidel/ha-enisyst` with category **Integration**, install it and restart.

The integration icon is shown from Home Assistant 2026.3 on.

## Manual Installation

Copy the `custom_components/enisyst` folder into your HA `config/custom_components/` directory and restart.

## Configuration

Go to **Settings → Devices & Services → Add Integration** and search for **enisyst**.

You will need:
- **Username** (your eniserv.de login e-mail)
- **Password**
- **Station ID** (e.g. `001122AABBCC`)

## Sensors per Charger

| Sensor | Unit | Description |
|---|---|---|
| Status | – | OCPP status (A=free, B=occupied, C=charging, …) |
| Status Text | – | Human-readable status |
| Power | W | Current charging power |
| Current | A | Assigned charging current |
| Max Current | A | Maximum allowed current |
| Charged Energy | kWh | Energy charged in current session |
| Charging Time | h | Duration of current session |
| Mode | – | Charging mode (normal, …) |
| Enabled | – | Whether the charger is enabled |
| OCPP Connected | – | OCPP connection state |
| Modbus Connected | – | Modbus connection state |
| Firmware | – | Charger firmware version |

## Cookie Refresh

The WordPress session cookie is automatically renewed every **20 hours** in the background. If eniserv.de ends the session earlier, the integration logs in again on its own.

If eniserv.de rejects the password, for example after you changed it, Home Assistant asks for the new one. You do not need to remove the integration.
