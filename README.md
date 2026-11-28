# liquid-level-sensor

An optical water level sensor on an Arduino Nano ESP32 watches a fish
tank's water line and sends an alert when the water drops below the probe.

- **Phase 1 (now):** the board is a Matter contact sensor in Google Home.
  A Google Home automation sends the alert.
- **Phase 2 (later):** a generic event hub: an iOS app and a small backend.
  Devices send typed events, and rules trigger outcomes such as push
  notifications, device commands, and webhooks.

## Hardware

| Part | Notes |
|---|---|
| Arduino Nano ESP32 | ESP32-S3 (u-blox NORA-W106), Wi-Fi + BLE, 3.3 V GPIO |
| DFRobot SEN0205 (FS-IR02) | Photoelectric liquid level sensor, 5 V. Output HIGH (> 4.6 V) = liquid, LOW (< 0.1 V) = no liquid. ±0.5 mm. Sunlight can interfere. [Wiki](https://wiki.dfrobot.com/sen0205/) |
| 10 kΩ and 20 kΩ resistors | Voltage divider for the 5 V signal |

### Wiring

The sensor output is 5 V, and the Nano ESP32 pins accept only 3.3 V.
Do not connect the signal directly to a pin.

```
Sensor VCC ── VBUS (5 V, when USB powers the board)
Sensor GND ── GND
Sensor OUT ── 10 kΩ ──┬── D2
                      └── 20 kΩ ── GND
```

5 V × 20 / (10 + 20) ≈ 3.3 V at D2.

Mount the probe tip at the alert level. It is a point sensor: it only
tells if there is liquid at that height.

## Firmware: Matter contact sensor

Sketch: [`firmware/water_level_matter`](firmware/water_level_matter/water_level_matter.ino)

| Water at the probe | Contact state | LED (D13) |
|---|---|---|
| Yes | Closed | On |
| No | Open | Off |

A reading must stay the same for 3 s before the sketch reports it, so
ripples do not cause alerts.

### Build and flash

1. In the Arduino IDE Boards Manager, install **esp32 by Espressif
   Systems**, version 4.x. The Arduino "Arduino ESP32 Boards" package has no
   Matter library.
2. Tools > Board: **Arduino Nano ESP32** (from the Espressif package).
3. Tools > Partition Scheme: **Matter 4MB with spiffs**.
4. Tools > Erase All Flash Before Sketch Upload: **Enabled** (first upload).
5. Upload, then open the Serial Monitor at 115200 baud.

### Add to Google Home

1. You need a Google hub that supports Matter (for example a Nest Hub).
2. Google Home accepts an uncertified Matter device only after you create a
   Matter integration in the Google Home Developer Console with the test
   vendor and product IDs. Check the current steps before you commission.
3. Google Home app: **+ > Set up device > New device > Matter device**.
   Scan the QR code URL from the Serial Monitor, or type the manual pairing
   code.

To remove the device from its Matter fabric, type `decommission` in the
Serial Monitor.

### Alert automation

Google Home script editor:

- Starter: the sensor opens (water dropped).
- Action: `home.command.Notification`.
- Optional: a second automation when the sensor closes ("topped off").

Google says that automations are for convenience only. Test the alert for a
few days before you trust it.
