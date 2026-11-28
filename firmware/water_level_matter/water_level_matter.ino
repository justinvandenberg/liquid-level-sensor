// Water level sensor as a Matter contact sensor.
//
// Board: Arduino Nano ESP32, with Espressif's "esp32" core 4.0.0 or later
// (not Arduino's "arduino_esp32" package, which has no Matter library).
// The matter* helpers below come from the core's MatterHelpers.h.
// Tools > Partition Scheme: "Matter 4MB with spiffs".
//
// Mapping: water at the probe = contact Closed, no water = contact Open.
// In Google Home, "sensor opens" means the water dropped.
//
// Based on Espressif's MatterContactSensor example (Apache-2.0).

#include <Arduino.h>
#include <Matter.h>

// SEN0205 OUT, through a 10k/20k divider. The adapter has a 4.7k pull-up
// to 5 V, so a HIGH is about 2.9 V at the pin. The 20k also pulls the pin
// LOW when the sensor is disconnected, so a loose cable reads as "no water"
// and causes an alert instead of a silent failure.
const uint8_t SENSOR_PIN = D2;
// Mirrors the reported state: on = water at the probe.
const uint8_t LED_PIN = LED_BUILTIN;

// A reading must stay the same this long before it is reported.
// Ripples and splashes toggle the sensor output for short periods.
const uint32_t DEBOUNCE_MS = 3000;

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
  waterSensor.begin();
  matterSetExampleIdentity("Water Level Sensor");
  Matter.begin();
  // Prints the pairing codes if not commissioned, then waits up to 5 min.
  // It restarts the board if there is still no fabric, so the sensor is
  // read only after commissioning.
  matterWaitUntilReady();

  // The first reading is not debounced. loop() corrects it after
  // DEBOUNCE_MS if it was a ripple.
  lastRaw = readWater();
  lastRawChangeMs = millis();
  reportContact(lastRaw);
}

void loop() {
  matterRestartIfNoFabric();
  handleSerialCommands();

  bool raw = readWater();
  if (raw != lastRaw) {
    lastRaw = raw;
    lastRawChangeMs = millis();
  }

  bool stable = millis() - lastRawChangeMs >= DEBOUNCE_MS;
  if (stable && raw != waterSensor.getContact()) {
    reportContact(raw);
  }

  delay(100);
}
