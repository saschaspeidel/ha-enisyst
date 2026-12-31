# enisyst Wallbox Integration for Home Assistant (unoffical)
![logo](https://github.com/saschaspeidel/ha-enisyst/raw/main/logo.png)

> [!IMPORTANT]
> __Please note__, _that this integration is __not official__, nor is it supported by enisyst. I (saschaspeidel) am not affiliated with enisyst in any way. This integration is based on the eni.charge app and some reverse engineering_.

This custom integration connects Home Assistant to **enisyst** wallbox charging stations managed via [eniserv.de](https://eniserv.de).

> [!WARNING]
> **Breaking changes in 1.1.0**
> - Four values per charger are now binary sensors. `sensor.…` becomes `binary_sensor.…`, and `True`/`False` becomes `on`/`off`: *Enabled*, *OCPP Connected*, *Modbus Connected*, *Plug & Charge*. The old sensors are removed during the update. Their history is not carried over. Adjust automations, scripts and dashboards that use them.
> - Home Assistant 2026.10 or newer is required.
>
> All other entity IDs stay the same.

## Features

- Finds all charging points of a station, including ones added later
- Live values for each charger: status, power, current, energy, mode and more
- Reports each finished charging session with energy, duration and user
- Logs in again on its own when the session ends
- Setup, account change and new password in the Home Assistant UI

## Use cases

- See at a glance whether a charging point is free
- Get a notification when charging is finished
- Track the energy per charging session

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

| Field | Description |
|---|---|
| Username | E-mail address of your eniserv.de account |
| Password | Password of your eniserv.de account |
| Station ID | ID of your station, e.g. `001122AABBCC` |

To use another account later, open the integration, select ⋮ and then **Reconfigure**. Entities and history are kept. If eniserv.de rejects the password, Home Assistant asks for the new one by itself.

## Supported devices

All charging points that are assigned to a station on eniserv.de should work. The integration is tested with Alfen chargers. Stations that are not connected to eniserv.de are not supported.

## Entities per charger

### Sensors

| Entity | Unit | Description |
|---|---|---|
| Status | - | Status code (A = free, B = occupied, C = charging, …) |
| Status Text | - | Status in words, as sent by eniserv.de |
| Power | W | Current charging power |
| Assigned Current | A | Assigned charging current, also while nothing is charging |
| CM Current | A | Current assigned by the charging management |
| Max Current | A | Maximum allowed current |
| Min Current | A | Minimum current |
| Charged Energy | kWh | Energy since the car was plugged in |
| Last Session | kWh | Energy of the last finished session, kept after unplugging |
| Charging Time | h | Time since the car was plugged in, also while it is not charging |
| Charging Mode | - | Charging mode (normal, …) |
| Active User ID | - | User of the current session |
| Firmware | - | Firmware version, disabled by default |
| Regulation Reason | - | Reason for a reduced current, disabled by default |

### Binary sensors

| Entity | Description |
|---|---|
| Enabled | Value `enabled` from eniserv.de |
| OCPP Connected | Whether the OCPP connection is up |
| Modbus Connected | Whether the Modbus connection is up |
| Plug & Charge | Value `plugAndCharge` from eniserv.de |

### Events

*Charging finished* fires when the status changes from C (charging) to another one. It has these attributes:

| Attribute | Description |
|---|---|
| `energy` | Charged energy in kWh |
| `duration` | Time spent charging in seconds, without breaks |
| `started_at`, `ended_at` | Start of charging and end of charging |
| `user_id` | User of the session, if eniserv.de reports one |

If charging pauses and continues while the car stays plugged in, the event fires at each stop. The values then cover the whole time since the car was plugged in, so do not add them up. Times are accurate to about 30 seconds. If Home Assistant starts while a car is charging, the time of plugging in counts as the start. A session that ends while Home Assistant is not running is not reported.

## Data updates

The integration polls eniserv.de every **30 seconds** and renews the login every 20 hours. After five failed polls in a row (about 2.5 minutes), the entities become unavailable until eniserv.de answers again.

New chargers appear automatically. If a charger is no longer reported, its entities become unavailable, and you can delete the device in Home Assistant.

## Example

Send a notification when a charging session ends. Replace the entity and the notification action with your own:

```yaml
alias: Charging finished
triggers:
  - trigger: state
    entity_id: event.my_charger_charging_finished
    not_from:
      - unavailable
    not_to:
      - unavailable
      - unknown
actions:
  - action: notify.notify
    data:
      message: "{{ trigger.to_state.attributes.energy }} kWh charged."
```

## Known limitations

- Read only: charging cannot be started, stopped or limited.
- An internet connection is required, because all data comes from eniserv.de.
- eniserv.de reports the charged energy in whole kWh.
- The interface of eniserv.de is not documented and can change at any time.

## Troubleshooting

- **Sign-in fails:** Check the account on [eniserv.de](https://eniserv.de/login/).
- **No charging points found:** Check the station ID and whether the charging points are assigned to your account.
- **Entities are unavailable:** eniserv.de is probably not reachable. The integration recovers on its own. The cause is in **Settings → System → Logs**.
- **Report a problem:** Open the integration, select ⋮ and then **Download diagnostics**, and attach the file to an [issue](https://github.com/saschaspeidel/ha-enisyst/issues). The integration's own part contains no account data, station ID or serial numbers. Check the file before you share it.

## Removal

1. Open **Settings → Devices & Services → enisyst Wallbox**.
2. Select ⋮ and then **Delete**.
3. Remove the integration in the Marketplace or delete the folder `custom_components/enisyst`.
4. Restart Home Assistant.
