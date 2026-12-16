# Kocom Control

Home Assistant custom integration for Kocom wallpad (코콤 월패드) via the complex server.

## Features

- Living-room light (2 channels)
- Heating (6 zones)
- Connection pause switch (closes only the socket, keeps entity values)
- Visitor camera: latest visitor photo with visit time (to the second), 30-second polling, new-visitor event `kocom_visitor_new`

## Install (HACS custom repository or manual)

Manual: copy `custom_components/kocom_control` into your Home Assistant `/config/custom_components/`, restart, then add the integration in Settings > Devices & services.

You need your complex server IP, Kocom account ID and password. Credentials are stored only in Home Assistant config entry.

## Notes

- One account allows one session. A duplicate login kicks the phone app or this integration.
- Doorbell alerts are FCM-only, so new visitors are detected by polling the visit list.
- Do not disable the integration for tests; use the connection pause switch instead, or Matter Hub room/name settings may reset.

## Version

0.3.1
