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
#include <atomic>

// SEN0205 OUT, through a 2k/10k divider. The adapter has a 4.7k pull-up
// to 5 V, so a HIGH is about 3.0 V at the pin. If the adapter cable (P2)
// disconnects, the 10k pulls the pin LOW: "no water", and an alert. If the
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

// The Matter stack opens the pairing window for 15 min at Matter.begin()
// (CONFIG_CHIP_DISCOVERY_TIMEOUT_SECS=900 in core 4.0.0 for the ESP32-S3).
// When the window expires, the stack does not open it again by itself. If the window closes before pairing, the
// sketch restarts the board, which opens a new window. The condition must
// stay true this long, so that a restart cannot occur in the short time
// between the window close and the session start of a pairing.
const uint32_t PAIRING_CLOSED_RESTART_MS = 10000;

// Set by the Matter event callback, which runs on the CHIP task.
// Assume that the window is open after Matter.begin(), so that a missed
// "opened" event cannot cause a restart.
std::atomic<bool> pairingWindowOpen{true};
std::atomic<bool> pairingSessionActive{false};

// The longest accepted Serial command. Longer input is ignored, so that a
// stream with no line ending cannot fill the memory.
const size_t SERIAL_COMMAND_MAX = 32;
// A command with no line ending runs after this long with no new bytes, so
// that the Serial Monitor's "No line ending" setting also works.
const uint32_t SERIAL_COMMAND_IDLE_MS = 1000;
String serialCommand;
bool serialCommandTooLong = false;
uint32_t serialLastByteMs = 0;

bool lastRaw = false;
uint32_t lastRawChangeMs = 0;
// Prevents a log line every loop while a failed update is retried.
bool reportErrorShown = false;

bool readWater() {
  // SEN0205 output is HIGH when liquid is at the probe.
  return digitalRead(SENSOR_PIN) == HIGH;
}

// Stops the firmware. The LED must not show "water present" while the
// firmware is halted.
void halt(const char *message) {
  digitalWrite(LED_PIN, LOW);
  Serial.println(message);
  while (true) {
    delay(1000);
  }
}

// Runs the collected command and clears the buffer.
// The Nano ESP32 has no free boot button for the example's long-press
// reset, so decommissioning is a Serial command instead.
void runSerialCommand() {
  if (serialCommandTooLong) {
    Serial.println("Error: the Serial command is too long. Ignored.");
  } else {
    serialCommand.trim();
    if (serialCommand == "decommission") {
      Serial.println("Decommissioning. Commission the device again after restart.");
      Matter.decommission();
    }
  }
  serialCommand = "";
  serialCommandTooLong = false;
}

// Reads only the bytes that are already received, so that loop() reads the
// probe every period even when Serial data keeps arriving.
// Stream::readStringUntil() does not return while bytes keep arriving
// without a line ending.
void handleSerialCommands() {
  for (int count = Serial.available(); count > 0; count--) {
    char c = Serial.read();
    serialLastByteMs = millis();
    if (c == '\n' || c == '\r') {
      runSerialCommand();
    } else if (serialCommand.length() < SERIAL_COMMAND_MAX) {
      serialCommand += c;
    } else {
      serialCommandTooLong = true;
    }
  }
  bool pending = serialCommand.length() > 0 || serialCommandTooLong;
  if (pending && millis() - serialLastByteMs >= SERIAL_COMMAND_IDLE_MS) {
    runSerialCommand();
  }
}

// Waits until the reading stays the same for DEBOUNCE_MS and returns it.
// If the input does not become stable before STARTUP_STABLE_MAX_MS, it
// returns "water present". An input that changes all the time means water
// at the probe height, not below it. loop() then reports Open only after
// DEBOUNCE_MS of continuous dry, the same rule as at all other times.
bool readStableWater() {
  const uint32_t startMs = millis();
  bool value = readWater();
  uint32_t sinceMs = millis();
  while (millis() - sinceMs < DEBOUNCE_MS) {
    if (millis() - startMs >= STARTUP_STABLE_MAX_MS) {
      Serial.println("Sensor input is unstable. Starting as water present.");
      return true;
    }
    delay(100);
    bool now = readWater();
    if (now != value) {
      value = now;
      sinceMs = millis();
    }
  }
  return value;
}

// Runs on the CHIP task: it only sets flags.
void onMatterEvent(matterEvent_t event, const chip::DeviceLayer::ChipDeviceEvent *) {
  switch (event) {
    // After a failed pairing attempt, the stack opens the window again but
    // does not send SESSION_STOPPED. An open window means no active session.
    case MATTER_COMMISSIONING_WINDOW_OPEN:
      pairingWindowOpen = true;
      pairingSessionActive = false;
      break;
    case MATTER_COMMISSIONING_WINDOW_CLOSED:    pairingWindowOpen = false; break;
    case MATTER_COMMISSIONING_SESSION_STARTED:  pairingSessionActive = true; break;
    case MATTER_COMMISSIONING_SESSION_STOPPED:  pairingSessionActive = false; break;
    default:                                    break;
  }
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
    halt("Error: Matter.begin() failed. Halted. Restart the board.");
  }
  if (Matter.isDeviceCommissioned()) {
    return;
  }

  Serial.println("Not commissioned. Add the device in Google Home with:");
  Serial.printf("Manual pairing code: %s\r\n", Matter.getManualPairingCode().c_str());
  Serial.printf("QR code URL: %s\r\n", Matter.getOnboardingQRCodeUrl().c_str());
  uint32_t pairingClosedSinceMs = 0;
  while (!Matter.isDeviceCommissioned()) {
    updateWaterState();

    if (pairingWindowOpen || pairingSessionActive) {
      pairingClosedSinceMs = 0;
    } else if (pairingClosedSinceMs == 0) {
      pairingClosedSinceMs = millis();
    } else if (millis() - pairingClosedSinceMs >= PAIRING_CLOSED_RESTART_MS) {
      Serial.println("Pairing window closed. Restarting to open it again.");
      delay(500);  // Lets the log line reach the Serial Monitor.
      // The window can open, or a session can start, during the delay.
      if (pairingWindowOpen || pairingSessionActive || Matter.isDeviceCommissioned()) {
        Serial.println("Pairing is active again. Restart cancelled.");
        pairingClosedSinceMs = 0;
      } else {
        ESP.restart();
      }
    }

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
  // Without the endpoint, setContact() always fails, and Google Home
  // would get a device that never reports. A retry gets the same result.
  if (!waterSensor.begin()) {
    halt("Error: the Matter contact sensor endpoint did not start. Halted. Restart the board.");
  }

  // The endpoint starts Open. Set the real, stable state before
  // Matter.begin(): the library keeps it and applies it when the stack
  // starts. Otherwise a controller can read Open after a restart while the
  // probe is wet, and send a false low-water alert.
  lastRaw = readStableWater();
  lastRawChangeMs = millis();
  reportContact(lastRaw);

  matterSetExampleIdentity("Water Level Sensor");
  Matter.onEvent(onMatterEvent);
  Matter.begin();
  waitForCommissioning();
}

void loop() {
  matterRestartIfNoFabric();
  handleSerialCommands();
  updateWaterState();
  delay(100);
}
