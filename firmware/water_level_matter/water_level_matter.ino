// Water level sensor as a Matter contact sensor.
//
// Board: Arduino Nano ESP32, with Espressif's "esp32" core 4.0.0 or later
// (not Arduino's "arduino_esp32" package, which has no Matter library).
// The matter* helpers below come from the core's MatterHelpers.h.
// Tools > Partition Scheme: "With FAT partition (default)". The Nano
// uploads over DFU, which does not change the partition table, and the
// default table has the nvs partition that Matter needs.
//
// Mapping: water at the probe = contact Closed, no water = contact Open.
// In Google Home, "sensor opens" means the water dropped.
//
// Based on Espressif's MatterContactSensor example (Apache-2.0).

#include <Arduino.h>
#include <Matter.h>

// SEN0205 OUT, through a 10k/20k divider. The adapter has a 4.7k pull-up
// to 5 V, so a HIGH is about 2.9 V at the pin. If the adapter cable (P2)
// disconnects, the 20k pulls the pin LOW: "no water", and an alert. If the
// probe (P1) disconnects, the pull-up holds the pin HIGH: "water present",
// the same as a wet probe. The sketch cannot detect that fault.
const uint8_t SENSOR_PIN = D2;
// Mirrors the reported state: on = water at the probe.
const uint8_t LED_PIN = LED_BUILTIN;

// A reading must stay the same this long before it is reported.
// Ripples and splashes toggle the sensor output for short periods.
const uint32_t DEBOUNCE_MS = 3000;
// Limit for the startup wait for a stable reading, so that a sensor that
// changes all the time cannot stop Matter from starting.
const uint32_t STARTUP_STABLE_MAX_MS = 30000;

MatterContactSensor waterSensor;

// Time to wait for the USB Serial Monitor before Matter prints the pairing
// codes. The codes print only once, and the Nano ESP32 uses native USB.
const uint32_t SERIAL_WAIT_MS = 5000;

bool lastRaw = false;
uint32_t lastRawChangeMs = 0;
// Prevents a log line every loop while a failed update is retried.
bool reportErrorShown = false;

bool readWater() {
  // SEN0205 output is HIGH when liquid is at the probe.
  return digitalRead(SENSOR_PIN) == HIGH;
}

// The Nano ESP32 has no free boot button for the example's long-press
// reset, so decommissioning is a Serial command instead.
void handleSerialCommands() {
  if (!Serial.available()) {
    return;
  }
  String command = Serial.readStringUntil('\n');
  command.trim();
  if (command == "decommission") {
    Serial.println("Decommissioning. Commission the device again after restart.");
    Matter.decommission();
  }
}

// Waits until the reading stays the same for DEBOUNCE_MS and returns it.
// If the input does not become stable before STARTUP_STABLE_MAX_MS, it
// returns the state that was present for most of the wait. The last
// sample could be a short pulse, and a short dry pulse must not give a
// false Open.
bool readStableWater() {
  const uint32_t startMs = millis();
  bool value = readWater();
  uint32_t sinceMs = millis();
  uint32_t wetSamples = 0;
  uint32_t drySamples = 0;
  while (millis() - sinceMs < DEBOUNCE_MS) {
    if (millis() - startMs >= STARTUP_STABLE_MAX_MS) {
      bool majority = wetSamples >= drySamples;
      Serial.printf("Sensor input is unstable. Using the majority state: water %s.\r\n",
                    majority ? "present" : "missing");
      return majority;
    }
    delay(100);
    bool now = readWater();
    if (now) {
      wetSamples++;
    } else {
      drySamples++;
    }
    if (now != value) {
      value = now;
      sinceMs = millis();
    }
  }
  return value;
}

// Reads the probe and reports a change after it is stable for DEBOUNCE_MS.
void updateWaterState() {
  bool raw = readWater();
  if (raw != lastRaw) {
    lastRaw = raw;
    lastRawChangeMs = millis();
  }

  bool stable = millis() - lastRawChangeMs >= DEBOUNCE_MS;
  if (stable && raw != waterSensor.getContact()) {
    reportContact(raw);
  }
}

// Replaces the core's matterWaitUntilReady(), which blocks without a
// sensor read. If the board is already commissioned, it returns at once,
// so loop() keeps the contact state current while the controller
// connects. Otherwise it prints the pairing codes and keeps the sensor
// read until commissioning is complete.
void waitForCommissioning() {
  if (!Matter.isStackStarted()) {
    // The LED must not show "water present" while the firmware is halted.
    digitalWrite(LED_PIN, LOW);
    Serial.println("Error: Matter.begin() failed. Halted. Restart the board.");
    while (true) {
      delay(1000);
    }
  }
  if (Matter.isDeviceCommissioned()) {
    return;
  }

  Serial.println("Not commissioned. Add the device in Google Home with:");
  Serial.printf("Manual pairing code: %s\r\n", Matter.getManualPairingCode().c_str());
  Serial.printf("QR code URL: %s\r\n", Matter.getOnboardingQRCodeUrl().c_str());
  while (!Matter.isDeviceCommissioned()) {
    updateWaterState();
    delay(100);
  }
  Serial.println("Commissioned.");
}

// Sends the state to Matter. The LED and the log change only when Matter
// accepts the state, so they always agree with Google Home. If the update
// fails, getContact() keeps the old state and loop() tries again.
void reportContact(bool water) {
  if (!waterSensor.setContact(water)) {
    if (!reportErrorShown) {
      Serial.println("Error: Matter did not accept the contact state. Retrying.");
      reportErrorShown = true;
    }
    return;
  }
  reportErrorShown = false;
  digitalWrite(LED_PIN, water ? HIGH : LOW);
  Serial.printf("Water %s.\r\n", water ? "present (Closed)" : "missing (Open)");
}

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < SERIAL_WAIT_MS) {
    delay(10);
  }
  pinMode(SENSOR_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  // The ESP32-S3 commissions over BLE: Google Home sends the Wi-Fi
  // credentials, so the sketch has none.
  if (!waterSensor.begin()) {
    Serial.println("Error: the Matter contact sensor endpoint did not start.");
  }

  // The endpoint starts Open. Set the real, stable state before
  // Matter.begin(): the library keeps it and applies it when the stack
  // starts. Otherwise a controller can read Open after a restart while the
  // probe is wet, and send a false low-water alert.
  lastRaw = readStableWater();
  lastRawChangeMs = millis();
  reportContact(lastRaw);

  matterSetExampleIdentity("Water Level Sensor");
  Matter.begin();
  waitForCommissioning();
}

void loop() {
  matterRestartIfNoFabric();
  handleSerialCommands();
  updateWaterState();
  delay(100);
}
