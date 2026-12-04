# nano-esp32-liquid-level-sensor

An optical water level sensor on an Arduino Nano ESP32 watches a water
line and sends an alert when the water drops below the probe.

The board is a Matter contact sensor in Google Home. A Google Home
automation sends the alert.

## Hardware

| Part | Notes |
|---|---|
| Arduino Nano ESP32 | ESP32-S3 (u-blox NORA-W106), Wi-Fi + BLE, 3.3 V GPIO |
| DFRobot SEN0205 (FS-IR02) | Photoelectric liquid level sensor, 5 V. Output HIGH (> 4.6 V) = liquid, LOW (< 0.1 V) = no liquid. ±0.5 mm. Sunlight can interfere. [Wiki](https://wiki.dfrobot.com/sen0205/) |
| 2 kΩ and 10 kΩ resistors | Voltage divider for the 5 V signal |

### Connections

The sensor has two parts: the probe and the Gravity adapter board. The
probe connects to the adapter. The adapter connects to the Nano ESP32.

![Wiring diagram](docs/wiring.svg)

The script [`docs/wiring.py`](docs/wiring.py) draws the diagram with
[schemdraw](https://schemdraw.readthedocs.io/). If you change the
wiring, change the script and the tables below, then draw the diagram
again:

```sh
pipx run docs/wiring.py
```

The pin data comes from the DFRobot
[schematic](https://dfimg.dfrobot.com/wiki/17466/SEN0205_fs-ir02_schematics_1.0.pdf).
DFRobot does not give the wire colors in text. Compare the colors with the
labels on your adapter before you apply power.

#### Probe to adapter (4-pin XH2.54 connector, P1)

| P1 pin | Function | Probe wire (unofficial source) |
|---|---|---|
| 1 | GND | Red |
| 2 | GND | Yellow |
| 3 | VCC (through 360 Ω, for the IR LED) | Blue |
| 4 | OUT | White |

The probe plugs into the adapter. You usually do not need to change this
connection.

#### Adapter to Nano ESP32 (3-pin PH2.0 Gravity connector, P2)

| P2 pin | Adapter label | Connect to |
|---|---|---|
| 1 | OUT (signal) | D2, through the divider below |
| 2 | VCC | VBUS (5 V) |
| 3 | GND | GND |

```
Adapter VCC ── VBUS (5 V)
Adapter GND ── GND
Adapter OUT ── 2 kΩ ── D2 ── 10 kΩ ── GND
```

CAUTION: Do not connect OUT directly to a pin. The adapter pulls OUT up to
5 V, and the Nano ESP32 pins accept only 3.3 V. A 5 V signal can cause
damage to the board.

Notes:

- VBUS supplies 5 V only when USB supplies power to the board. On the Nano
  ESP32, VBUS is on by default, with no solder jumper.
- The adapter has a 4.7 kΩ pull-up resistor from VCC to OUT, and no
  active parts. The probe only pulls OUT LOW. The pull-up adds to the
  2 kΩ resistor. Thus a HIGH at D2 is
  5 V × 10 / (4.7 + 2 + 10) ≈ 3.0 V, not 3.3 V. USB supplies 4.75 V to
  5.25 V, so D2 is 2.8 V to 3.1 V.
- Put the 2 kΩ resistor between OUT and D2, and the 10 kΩ resistor
  between D2 and GND. If you swap them, D2 is approximately 0.6 V and
  never reads HIGH. Do not use a 20 kΩ resistor (red-black-black-red-brown)
  in place of the 2 kΩ resistor (red-black-black-brown-brown).
- Connect the 10 kΩ resistor directly at the D2 pin: on the same screw
  terminal or breadboard row. Then a break anywhere between OUT and D2
  still leaves D2 pulled LOW, and you get an alert. If the 10 kΩ resistor
  connects somewhere along the wire instead, a break between that point
  and D2 leaves D2 floating, and the reading is random.
- Other pairs also work if D2 stays between 2.5 V and 3.3 V. For example,
  10 kΩ to D2 and 20 kΩ to GND gives 2.7 V to 3.0 V.
- The ESP32-S3 reads HIGH at 0.75 × VDD or more: 2.475 V at 3.3 V
  (ESP32-S3 Series Datasheet v2.2, Table 5-4). The expected 3.0 V wet
  reading is above this limit. To make sure, measure D2 with a multimeter
  when water touches the probe.
- A disconnected part has a different result for each location:
  - **P2 (adapter to board) or the signal wire to D2:** the 10 kΩ
    resistor at D2 pulls D2 to GND. The sketch reports "no water", and
    you get an alert.
  - **The 10 kΩ resistor:** nothing divides the voltage. When the probe
    is wet, D2 goes to approximately 5 V, which can damage the board.
    Make sure that both legs of this resistor are held firmly.
  - **P1 (probe to adapter):** the adapter pull-up holds OUT HIGH. D2
    reads approximately 3.0 V, the same as a wet probe. The sketch reports
    "water present", and you get **no alert**, even if the water level
    goes down.
- The sketch cannot tell a disconnected probe from a wet probe. Make sure
  that the P1 connector is fully engaged and that the cable has strain
  relief. Do the P1 check below again after you move the sensor.

#### Bench check before you install it

1. Connect the parts as shown above. Do not connect USB yet.
2. Connect USB to the board.
3. Measure the voltage between D2 and GND. Dry probe: approximately 0 V.
4. Put the probe tip in a glass of water. Measure again: approximately
   3.0 V.
5. If a measurement is more than 3.3 V, disconnect USB. Then examine the
   divider.
6. P2 check: keep the probe tip in the water (D2 at approximately 3.0 V).
   Disconnect the Gravity cable from the adapter. D2 must go to
   approximately 0 V ("no water"). Connect the cable again. To check that
   this disconnect also sends an alert, do the alert test below after
   you set up Google Home.
7. P1 check: remove the probe from the water and dry the tip. Make sure
   that D2 is approximately 0 V.
8. Disconnect the probe from the adapter. D2 goes to approximately 3.0 V
   ("water present"). This result shows the limit above.
9. Connect the probe again. Make sure that D2 goes back to approximately
   0 V.

Mount the probe tip at the alert level. It is a point sensor: it only
tells if there is liquid at that height. Keep the probe out of direct
sunlight and bright light, because they can cause interference.

## Firmware: Matter contact sensor

Sketch: [`firmware/water_level_matter`](firmware/water_level_matter/water_level_matter.ino)

| Water at the probe | Contact state | LED (D13) |
|---|---|---|
| Yes | Closed | On |
| No | Open | Off |

A reading must stay the same for 3 s before the sketch reports it, so
ripples do not cause alerts. At startup, the sketch also waits for a
stable reading and sets the contact state before Matter starts. Thus a
restart with water at the probe does not show a false Open. If the
reading does not become stable within 30 s, the sketch starts as "water
present". It then reports Open only after 3 s of continuous dry.

### Build and flash

1. Arduino IDE > Settings > Additional boards manager URLs: add
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`.
   The default Arduino index has the Espressif core only up to 3.3.12.
2. In the Boards Manager, install **esp32 by Espressif Systems**, version
   4.0.0 or later. The Arduino "Arduino ESP32 Boards" package has no
   Matter library.
3. Tools > Board: **Arduino Nano ESP32** (from the Espressif package).
4. Tools > Partition Scheme: **With FAT partition (default)**.
5. Upload. Then open the Serial Monitor at 115200 baud within 5 s.

Why the default partition scheme: the Nano uploads over DFU, and DFU
writes only the application. It does not change the partition table that
is in flash. The Nano default table has the `nvs` partition that Matter
uses and a 3 MB application partition. It also keeps the `factory`
partition for double-reset recovery. Do not select "Matter 4MB with
spiffs". That table has no `factory` partition, and a DFU upload does
not install it.

Status: on the first Nano, the upload and the bench test passed. At
startup with water at the probe, the sketch reports Closed, with no
false Open. A dry probe gives Open, and a wet probe gives Closed, each
after 3 s. Commissioning in Google Home and the alert notification
also passed. We did not test the double-reset recovery yet.

With `arduino-cli` instead of the IDE:

```sh
U=https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@4.0.0 --additional-urls $U
arduino-cli compile --fqbn esp32:esp32:nano_nora firmware/water_level_matter
arduino-cli upload -p <port> --fqbn esp32:esp32:nano_nora firmware/water_level_matter
```

`arduino-cli board list` shows the port, for example
`/dev/cu.usbmodem...`.

#### Upload on a Mac with Apple silicon

The `dfu-util` that the Arduino package installs (0.11.0-arduino5) is
an Intel (x86_64) program. Without Rosetta, the upload fails with
`bad CPU type in executable`, from the IDE and from `arduino-cli`. Do
one of these:

- Install Rosetta: `softwareupdate --install-rosetta --agree-to-license`.
  Then the IDE and `arduino-cli upload` operate as usual.
- Or install the native `dfu-util` and upload with it directly:

  ```sh
  brew install dfu-util
  arduino-cli compile --fqbn esp32:esp32:nano_nora \
    --output-dir build firmware/water_level_matter
  dfu-util --device 0x2341:0x0070 -D build/water_level_matter.ino.bin
  ```

  Do not add `-Q`. Only the Arduino version of `dfu-util` has it. This
  `dfu-util` does not restart the board after the upload: push the reset
  button once. Do not push it two times, because a double reset starts
  the recovery bootloader.

To run the host simulation of the startup and pairing logic (no board,
needs a C++17 compiler):

```sh
python3 test/sim_startup.py
```

The sketch prints the pairing codes only once. If you miss them, push the
reset button on the board.

Lines that the board sends while no Serial Monitor is open can be lost.
On the first board, a "Water present" line did not show in a monitor
that we opened after the state change. Do not use the Serial log as
the only record of the state. The LED (D13) always shows the last state
that Matter accepted.

The pairing window stays open for 15 min. If you do not pair the board in
that time, the board restarts by itself and opens a new window. The
pairing codes do not change.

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

The automation editor in the Google Home app does not support this
sensor yet. It shows "support coming soon". Use the script editor:

1. Open [home.google.com/automations](https://home.google.com/automations)
   and sign in with the account of your hub. The script editor is in
   Public Preview.
2. Click **Add new**. Replace the full template with this script:

   ```yaml
   metadata:
     name: Liquid level low
     description: The liquid dropped below the level sensor.

   automations:
     starters:
       # Open (100) = no liquid at the probe. Closed (0) = liquid present.
       - type: device.state.OpenClose
         device: DEVICE NAME - ROOM NAME
         state: openPercent
         is: 100

     actions:
       - type: home.command.Notification
         title: Liquid level low
         body: The liquid level is below the sensor. Refill needed.
         members:
           - YOUR GOOGLE ACCOUNT EMAIL
   ```

3. On the `device:` line, delete the placeholder and push Ctrl+Space.
   Select the sensor from the list. The editor writes it as
   `Name - Room`.
4. Put each email address that gets the alert on its own line under
   `members:`, with a `-`.
5. Click **Save**. The editor checks the script, and if there are no
   errors, the automation is active.

The script editor shows the Matter contact sensor with the `OpenClose`
state: `openPercent` 100 is Open (no liquid), and 0 is Closed.

Optional: a second automation with `is: 0` for "liquid level restored".

Alert test, after you set up the automation:

1. Put the probe tip in water. Make sure that Google Home shows the
   sensor as Closed.
2. Disconnect the Gravity cable (P2) from the adapter. Keep it
   disconnected until Google Home shows Open. The sketch reports Open only
   after 3 s of continuous dry readings, so this can take a few seconds
   more than 3 s.
3. Make sure that your phone gets the notification.
4. Connect the cable again. Make sure that the sensor goes back to
   Closed.

Google says that automations are for convenience only. Test the alert for a
few days before you trust it.

Limit: if the board loses power or Wi-Fi, it sends no alert. The contact
state does not change, so the automation does not start.
