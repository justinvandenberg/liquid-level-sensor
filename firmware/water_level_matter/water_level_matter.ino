// Water level sensor as a Matter contact sensor.
//
// Board: Arduino Nano ESP32, with Espressif's "esp32" core 4.x (not
// Arduino's "arduino_esp32" package, which has no Matter library).
// Tools > Partition Scheme: "Matter 4MB with spiffs".
//
// Mapping: water at the probe = contact Closed, no water = contact Open.
// In Google Home, "sensor opens" means the water dropped.
//
// Based on Espressif's MatterContactSensor example (Apache-2.0).

#include <Arduino.h>
#include <Matter.h>

// SEN0205 signal, through a 10k/20k divider (5 V -> 3.3 V).
const uint8_t SENSOR_PIN = D2;
// Mirrors the reported state: on = water at the probe.
const uint8_t LED_PIN = LED_BUILTIN;

// A reading must stay the same this long before it is reported.
// Ripples and splashes toggle the sensor output for short periods.
const uint32_t DEBOUNCE_MS = 3000;

MatterContactSensor waterSensor;

bool lastRaw = false;
uint32_t lastRawChangeMs = 0;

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

void setup() {
  Serial.begin(115200);
  pinMode(SENSOR_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  // The ESP32-S3 commissions over BLE: Google Home sends the Wi-Fi
  // credentials, so the sketch has none.
  waterSensor.begin();
  matterSetExampleIdentity("Water Level Sensor");
  Matter.begin();
  // Blocks until the device is commissioned and connected.
  matterWaitUntilReady();

  lastRaw = readWater();
  lastRawChangeMs = millis();
  waterSensor.setContact(lastRaw);
  digitalWrite(LED_PIN, lastRaw ? HIGH : LOW);
  Serial.printf("Start: water %s.\r\n", lastRaw ? "present" : "missing");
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
    waterSensor.setContact(raw);
    digitalWrite(LED_PIN, raw ? HIGH : LOW);
    Serial.printf("Water %s.\r\n", raw ? "present (Closed)" : "missing (Open)");
  }

  delay(100);
}
