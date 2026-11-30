# ha_smartnora

Home Assistant integration for [Smart NORA](https://smart-nora.eu/): exposes Home Assistant entities to
Google Home / Google Assistant – without Node-RED and without making Home Assistant reachable from the internet.

> **Unofficial integration**, created with the consent of Andrei Tatar, the developer of Smart NORA.
> It re-implements the protocol of [node-red-contrib-smartnora](https://github.com/andrei-tatar/node-red-contrib-smartnora)
> (see [PROTOCOL.md](PROTOCOL.md)). This protocol is **not a stable public API** and may change; the integration
> may then stop working until it is updated. Please report questions and bugs here as an
> [issue](https://github.com/joside/ha_smartnora/issues), not to Smart NORA support.

## Supported entities

| HA domain | Google device | Voice command (example) |
|---|---|---|
| `scene`, `script` | Scene | "Hey Google, activate Evening" |
| `switch`, `input_boolean` | Switch | "… turn on the coffee machine" |
| `light` | Light (brightness and RGB color, if supported) | "… set the living room to 40 %" |
| `climate` | Thermostat (mode, target temperature) | "… set the bathroom to 22 degrees" |

Room = HA area of the entity (or of its device), name = display name.

### Reversible scenes ("… deactivate")

If a **script** has a `deactivate` field, it is created as a reversible Google scene. The script then receives
`deactivate: false` on "activate" and `deactivate: true` on "deactivate":

```yaml
fields:
  deactivate:
    default: false
    selector:
      boolean:
sequence:
  - if: "{{ deactivate | default(false) | bool }}"
    then: [...]   # deactivate
    else: [...]   # activate
```

## Installation

### HACS (recommended)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=joside&repository=ha_smartnora&category=integration)

1. Search for **"Smart NORA"** in HACS (or use the button above).
2. Download it and restart Home Assistant.

As long as the integration does not yet appear in the HACS default list: HACS → ⋮ → *Custom repositories*
→ add `https://github.com/joside/ha_smartnora` with type *Integration*.

### Manual

Copy `custom_components/smartnora` to `config/custom_components/` and restart Home Assistant.

### Setup

1. [![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=smartnora)
   or *Settings → Devices & services → Add integration → Smart NORA*.
2. Choose the sign-in method:
   - **Google sign-in (SSO token):** In the dialog, open the *helper page* (`/api/smartnora/sso` on your HA),
     click *Sign in*, sign in with Google in the popup, then copy the token and paste it.
     Allow popups for your HA address if necessary.
   - **Email and password:** for accounts with a password.

   Enter the credentials or token. Choose any **group** (default `homeassistant`), but **not** the group used in Node-RED.
3. *Configure* → select entities. After saving, the integration syncs with Google.

## Running alongside Node-RED

Different groups run in parallel. Devices with the same name (e.g. a scene in Node-RED and in HA)
confuse Google – so migrate scenes one by one: create them in HA, expose them, remove the Node-RED node.
Google routines that point to old devices have to be linked again.

## Troubleshooting

```yaml
logger:
  logs:
    custom_components.smartnora: debug
```

## Not implemented yet

Local execution (UDP), color temperature for lights, covers, sensors,
notifications, two-factor (PIN), overriding names/rooms via options.

## Thanks

Smart NORA and the Node-RED plugin are made by [Andrei Tatar](https://github.com/andrei-tatar).
This integration is an independent re-implementation and is not officially affiliated with Smart NORA.
A Smart NORA account is required for Google Home devices (free for up to 5 devices, subscription above that).
