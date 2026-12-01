#!/usr/bin/env python3
"""Host simulation of the sketch's startup, pairing, and loop logic.

Extracts the constants, the state variables, and the functions from
readStableWater() to loop() from the sketch. Compiles them with mocks for
the clock, the probe, the Serial input, the contact sensor endpoint,
Matter, and ESP.restart(), and runs scripted cases. No board is needed.

Each case checks the result and the elapsed time against the sketch's
own constants. A separate check compares those constants with the
values that the README documents.

Usage: python3 test/sim_startup.py   (needs a C++17 compiler as `c++`)
"""

import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Wall-clock limit for one simulator run.
RUN_TIMEOUT_S = 60
SKETCH = ROOT / "firmware/water_level_matter/water_level_matter.ino"
# Declarations copied from the sketch, so the test uses the real values.
DECLARATIONS = [
    "const uint32_t DEBOUNCE_MS",
    "const uint32_t STARTUP_STABLE_MAX_MS",
    "const uint32_t PAIRING_CLOSED_RESTART_MS",
    "std::atomic<bool> pairingWindowOpen",
    "std::atomic<bool> pairingSessionActive",
    "const size_t SERIAL_COMMAND_MAX",
    "const uint32_t SERIAL_COMMAND_IDLE_MS",
    "String serialCommand",
    "bool serialCommandTooLong",
    "uint32_t serialLastByteMs",
    "bool lastRaw",
    "uint32_t lastRawChangeMs",
    "bool reportErrorShown",
]
# In the order that C++ needs: each function after the functions it calls.
FUNCTIONS = [
    "void halt(",
    "void runSerialCommand() {",
    "void handleSerialCommands() {",
    "bool readStableWater() {",
    "void onMatterEvent(",
    "void reportContact(",
    "void updateWaterState() {",
    "void waitForCommissioning() {",
    "void loop() {",
]

MOCKS = r"""
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <functional>
#include <map>
#include <string>

namespace chip { namespace DeviceLayer { struct ChipDeviceEvent {}; } }
enum matterEvent_t {
  MATTER_COMMISSIONING_WINDOW_OPEN,
  MATTER_COMMISSIONING_WINDOW_CLOSED,
  MATTER_COMMISSIONING_SESSION_STARTED,
  MATTER_COMMISSIONING_SESSION_STOPPED,
};

static uint32_t now_ms = 0;
static std::function<bool(uint32_t)> probe;
static std::function<void(uint32_t)> tick;
uint32_t millis() { return now_ms; }
// Advances the clock 1 ms at a time so that scripted events fire on time.
void delay(uint32_t d) {
  for (uint32_t i = 0; i < d; i++) {
    now_ms++;
    if (tick) tick(now_ms);
  }
}
bool readWater() { return probe(now_ms); }

// Arduino's String, with only the members that the sketch uses.
struct String : std::string {
  using std::string::string;
  String &operator=(const char *s) { std::string::operator=(s); return *this; }
  void trim() {
    size_t b = find_first_not_of(" \t\r\n");
    size_t e = find_last_not_of(" \t\r\n");
    *this = b == npos ? "" : substr(b, e - b + 1).c_str();
  }
};

// The received bytes that the sketch has not read yet.
static std::deque<char> serialInput;
struct {
  template <class... A> void printf(const char *, A...) {}
  void println(const char *) {}
  int available() { return (int)serialInput.size(); }
  int read() {
    if (serialInput.empty()) return -1;
    char c = serialInput.front();
    serialInput.pop_front();
    return c;
  }
} Serial;
struct Str { std::string v; const char *c_str() const { return v.c_str(); } };
struct {
  bool commissioned = false;
  int decommissions = 0;
  bool isStackStarted() { return true; }
  bool isDeviceCommissioned() { return commissioned; }
  void decommission() { decommissions++; }
  Str getManualPairingCode() { return {"x"}; }
  Str getOnboardingQRCodeUrl() { return {"x"}; }
} Matter;
void matterRestartIfNoFabric() {}
// The contact sensor endpoint. setContact() fails `failures` times, then
// accepts the state and records when it changed.
struct {
  bool contact = false;
  int failures = 0;
  int calls = 0;
  uint32_t changedAt = 0;
  bool getContact() { return contact; }
  bool setContact(bool v) {
    calls++;
    if (failures > 0) {
      failures--;
      return false;
    }
    if (v != contact) changedAt = now_ms;
    contact = v;
    return true;
  }
} waterSensor;
struct Restart {};
struct { void restart() { throw Restart{}; } } ESP;
const uint8_t LED_PIN = 0;
const int LOW = 0;
const int HIGH = 1;
void digitalWrite(int, int) {}
"""

CASES = r"""
int fails = 0;

void report(const char *name, bool ok, const char *detail) {
  printf("%-62s %s  %s\n", name, ok ? "PASS" : "FAIL", detail);
  fails += !ok;
}

// The values that the README documents. A change to a constant in the
// sketch must also change the README and this check.
void checkDocumentedConstants() {
  char d[64];
  snprintf(d, sizeof d, "%u ms", DEBOUNCE_MS);
  report("constant: DEBOUNCE_MS is 3 s (README)", DEBOUNCE_MS == 3000, d);
  snprintf(d, sizeof d, "%u ms", STARTUP_STABLE_MAX_MS);
  report("constant: STARTUP_STABLE_MAX_MS is 30 s (README)", STARTUP_STABLE_MAX_MS == 30000, d);
  snprintf(d, sizeof d, "%u ms", PAIRING_CLOSED_RESTART_MS);
  report("constant: PAIRING_CLOSED_RESTART_MS is 10 s", PAIRING_CLOSED_RESTART_MS == 10000, d);
}

// Thrown when the simulated time passes SIM_LIMIT_MS, so that a case
// that never returns fails alone and the other cases still run.
struct Timeout {};
const uint32_t SIM_LIMIT_MS = 3600000;

// Throws Timeout when the simulated time passes SIM_LIMIT_MS.
void enforceLimit(uint32_t t) {
  if (t > SIM_LIMIT_MS) {
    throw Timeout{};
  }
}

// The flag values at boot, saved from the sketch's own initializers
// before any case runs. Each simulated boot starts from these values.
bool bootWindowOpen;
bool bootSessionActive;

// Checks the returned state and the exact time when readStableWater() returned.
void stable(const char *name, std::function<bool(uint32_t)> p, bool expectWet, uint32_t expectMs) {
  now_ms = 0;
  tick = enforceLimit;
  probe = p;
  char d[80];
  try {
    bool r = readStableWater();
    bool ok = r == expectWet && now_ms == expectMs;
    snprintf(d, sizeof d, "%s at %u ms (expected %s at %u ms)", r ? "wet" : "dry", now_ms,
             expectWet ? "wet" : "dry", expectMs);
    report(name, ok, d);
  } catch (Timeout &) {
    snprintf(d, sizeof d, "TIMED OUT at %u ms (expected %s at %u ms)", now_ms, expectWet ? "wet" : "dry",
             expectMs);
    report(name, false, d);
  }
  tick = nullptr;
}

const int OPEN = MATTER_COMMISSIONING_WINDOW_OPEN;
const int CLOSED = MATTER_COMMISSIONING_WINDOW_CLOSED;
const int START = MATTER_COMMISSIONING_SESSION_STARTED;
const int STOP = MATTER_COMMISSIONING_SESSION_STOPPED;
const int DONE = -1;  // commissioning complete

enum Outcome { RESTARTED, COMMISSIONED, TIMED_OUT };
const char *outcomeName(Outcome o) {
  return o == RESTARTED ? "restarted" : o == COMMISSIONED ? "commissioned" : "TIMED OUT";
}

// Runs waitForCommissioning() with a timeline of events and returns how
// it ended. `at` receives the simulated time of the end.
Outcome pair(std::multimap<uint32_t, int> timeline, uint32_t &at) {
  now_ms = 0;
  pairingWindowOpen = bootWindowOpen;
  pairingSessionActive = bootSessionActive;
  Matter.commissioned = false;
  probe = [](uint32_t) { return true; };
  lastRaw = true;
  lastRawChangeMs = 0;
  waterSensor.contact = true;
  tick = [&](uint32_t t) {
    enforceLimit(t);
    auto range = timeline.equal_range(t);
    for (auto i = range.first; i != range.second; ++i) {
      if (i->second == DONE) {
        Matter.commissioned = true;
      } else {
        onMatterEvent((matterEvent_t)i->second, nullptr);
      }
    }
  };
  Outcome o = COMMISSIONED;
  try {
    waitForCommissioning();
  } catch (Restart &) {
    o = RESTARTED;
  } catch (Timeout &) {
    o = TIMED_OUT;
  }
  tick = nullptr;
  at = now_ms;
  return o;
}

// Expects a restart PAIRING_CLOSED_RESTART_MS after `closedAt`, plus the
// 500 ms log delay and up to one 100 ms loop period.
void expectRestart(const char *name, std::multimap<uint32_t, int> timeline, uint32_t closedAt) {
  uint32_t at = 0;
  Outcome o = pair(timeline, at);
  uint32_t lo = closedAt + PAIRING_CLOSED_RESTART_MS + 500;
  uint32_t hi = lo + 100;
  char d[80];
  snprintf(d, sizeof d, "%s at %u ms (expected restart at %u-%u ms)", outcomeName(o), at, lo, hi);
  report(name, o == RESTARTED && at >= lo && at <= hi, d);
}

// Expects waitForCommissioning() to return within one loop period after `doneAt`.
void expectCommissioned(const char *name, std::multimap<uint32_t, int> timeline, uint32_t doneAt) {
  uint32_t at = 0;
  Outcome o = pair(timeline, at);
  char d[80];
  snprintf(d, sizeof d, "%s at %u ms (expected commissioned at %u ms)", outcomeName(o), at, doneAt);
  report(name, o == COMMISSIONED && at >= doneAt && at <= doneAt + 100, d);
}

// Runs loop() from a stable state until the simulated time reaches `endMs`.
// The probe and the reported state start as `wet`.
void runLoop(std::function<bool(uint32_t)> p, bool wet, uint32_t endMs,
             std::function<void(uint32_t)> each = nullptr) {
  now_ms = 0;
  probe = p;
  lastRaw = wet;
  lastRawChangeMs = 0;
  reportErrorShown = false;
  waterSensor.contact = wet;
  waterSensor.calls = 0;
  waterSensor.changedAt = 0;
  serialInput.clear();
  serialCommand = "";
  serialCommandTooLong = false;
  Matter.decommissions = 0;
  tick = [&](uint32_t t) {
    enforceLimit(t);
    if (each) each(t);
  };
  try {
    while (now_ms < endMs) {
      loop();
    }
  } catch (Timeout &) {
    report("loop: simulated time limit", false, "TIMED OUT");
  }
  tick = nullptr;
}

// Expects one change to Open between `lo` and `hi` ms.
void expectOpen(const char *name, uint32_t lo, uint32_t hi) {
  char d[96];
  bool ok = !waterSensor.contact && waterSensor.changedAt >= lo && waterSensor.changedAt <= hi;
  snprintf(d, sizeof d, "%s at %u ms (expected Open at %u-%u ms)", waterSensor.contact ? "Closed" : "Open",
           waterSensor.changedAt, lo, hi);
  report(name, ok, d);
}

// Puts the bytes of `text` in the Serial input.
void send(const char *text) {
  for (const char *c = text; *c; c++) serialInput.push_back(*c);
}

void loopCases() {
  const uint32_t D = DEBOUNCE_MS;
  // A sample is taken every 100 ms loop period, so the report can be up
  // to one period after the debounce time.
  const uint32_t DRY = 10000;
  auto dryAfter = [](uint32_t t) { return t < DRY; };

  runLoop(dryAfter, true, 20000);
  expectOpen("loop: wet, then dry for the debounce time, reports Open", DRY + D, DRY + D + 100);

  runLoop([](uint32_t t) { return t < DRY || t >= DRY + DEBOUNCE_MS - 100; }, true, 20000);
  {
    char d[64];
    snprintf(d, sizeof d, "%s, %d update(s)", waterSensor.contact ? "Closed" : "Open", waterSensor.calls);
    report("loop: dry for less than the debounce time, no report", waterSensor.contact && waterSensor.calls == 0, d);
  }

  waterSensor.failures = 1;
  runLoop(dryAfter, true, 20000);
  {
    char d[96];
    bool ok = !waterSensor.contact && waterSensor.calls == 2 && waterSensor.changedAt >= DRY + D + 100 &&
              waterSensor.changedAt <= DRY + D + 200;
    snprintf(d, sizeof d, "%s at %u ms after %d update(s) (expected Open one period later, 2 updates)",
             waterSensor.contact ? "Closed" : "Open", waterSensor.changedAt, waterSensor.calls);
    report("loop: a failed update is retried on the next period", ok, d);
  }
  waterSensor.failures = 0;

  // One byte every 10 ms, with no line ending, for the full run.
  runLoop(dryAfter, true, 20000, [](uint32_t t) {
    if (t % 10 == 0) serialInput.push_back('x');
  });
  expectOpen("loop: Serial bytes with no line ending do not stop probe reads", DRY + D, DRY + D + 100);

  runLoop([](uint32_t) { return true; }, true, 1000, [](uint32_t t) {
    if (t == 100) send("decommission\n");
  });
  {
    char d[32];
    snprintf(d, sizeof d, "%d call(s)", Matter.decommissions);
    report("serial: decommission with a newline runs", Matter.decommissions == 1, d);
  }

  runLoop([](uint32_t) { return true; }, true, 3000, [](uint32_t t) {
    if (t == 100) send("decommission");
  });
  {
    char d[32];
    snprintf(d, sizeof d, "%d call(s)", Matter.decommissions);
    report("serial: decommission with no line ending runs after the idle time", Matter.decommissions == 1, d);
  }

  runLoop([](uint32_t) { return true; }, true, 1000, [](uint32_t t) {
    if (t == 100) send("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxdecommission\ndecommission\n");
  });
  {
    char d[32];
    snprintf(d, sizeof d, "%d call(s)", Matter.decommissions);
    report("serial: a too-long line is ignored, the next line runs", Matter.decommissions == 1, d);
  }
}

int main() {
  // Line buffering, so that the completed cases are visible if the runner
  // stops a hung simulator.
  setvbuf(stdout, nullptr, _IOLBF, 0);
  bootWindowOpen = pairingWindowOpen;
  bootSessionActive = pairingSessionActive;
  checkDocumentedConstants();

  const uint32_t D = DEBOUNCE_MS;
  const uint32_t MAX = STARTUP_STABLE_MAX_MS;
  stable("startup: stable wet", [](uint32_t) { return true; }, true, D);
  stable("startup: stable dry", [](uint32_t) { return false; }, false, D);
  stable("startup: 1.2 s dry / 0.8 s wet cycle", [](uint32_t t) { return (t % 2000) >= 1200; }, true, MAX);
  stable("startup: wet, 100 ms dry pulse every 2.9 s", [](uint32_t t) { return (t % 2900) >= 100; }, true, MAX);
  stable("startup: wet, dry pulse at the timeout",
         [](uint32_t t) { return !(t >= 29900 && t < 30100) && (t % 2900) >= 100; }, true, MAX);
  // The first dry sample is at 500 ms, then D of continuous dry.
  stable("startup: wet pulse, then stable dry", [](uint32_t t) { return t < 500; }, false, 500 + D);

  // The stack's first window is 15 min (CONFIG_CHIP_DISCOVERY_TIMEOUT_SECS=900).
  const uint32_t W = 900000;
  expectRestart("pairing: window expires, nobody pairs", {{W, CLOSED}}, W);
  expectCommissioned("pairing: window closes, session starts 50 ms later, done",
                     {{60000, CLOSED}, {60050, START}, {90000, DONE}}, 90000);
  expectRestart("pairing: failed attempt reopens window without STOPPED",
                {{60000, START}, {61000, CLOSED}, {70000, OPEN}, {W, CLOSED}}, W);
  expectCommissioned("pairing: failed attempt, then a retry succeeds",
                     {{60000, START}, {61000, CLOSED}, {70000, OPEN}, {100000, START}, {100050, CLOSED},
                      {130000, DONE}},
                     130000);
  expectRestart("pairing: last attempt fails, STOPPED, window stays closed",
                {{60000, START}, {61000, CLOSED}, {70000, STOP}}, 70000);
  // The restart is due at 70000 ms. The window opens and a session starts
  // during the 500 ms log delay, before ESP.restart().
  expectCommissioned("pairing: window reopens and a session starts just before the restart",
                     {{60000, CLOSED}, {70200, OPEN}, {70300, START}, {90000, DONE}}, 90000);

  loopCases();

  printf("%d failure(s)\n", fails);
  return fails;
}
"""


def extract(source: str, signature: str) -> str:
    """Returns the function that starts with `signature`, up to its closing brace at column 0."""
    start = source.index(signature)
    end = source.index("\n}\n", start) + 3
    return source[start:end]


def declaration(source: str, prefix: str) -> str:
    """Returns the full line that starts with `prefix`."""
    for line in source.splitlines():
        if line.startswith(prefix):
            return line + "\n"
    raise ValueError(f"not in the sketch: {prefix}")


def main() -> int:
    source = SKETCH.read_text()
    code = (
        MOCKS
        + "".join(declaration(source, d) for d in DECLARATIONS)
        + "".join(extract(source, f) for f in FUNCTIONS)
        + CASES
    )
    with tempfile.TemporaryDirectory() as tmp:
        cpp = pathlib.Path(tmp) / "sim.cpp"
        exe = pathlib.Path(tmp) / "sim"
        cpp.write_text(code)
        subprocess.run(["c++", "-std=c++17", "-Wall", "-o", str(exe), str(cpp)], check=True)
        # The simulated-time limit works only while the sketch calls delay().
        # If the sketch stops calling it, the simulated clock stops too, so
        # a wall-clock limit is necessary. A normal run takes under 1 s.
        try:
            return subprocess.run([str(exe)], timeout=RUN_TIMEOUT_S).returncode
        except subprocess.TimeoutExpired:
            print(f"FAIL: the simulator did not finish in {RUN_TIMEOUT_S} s. "
                  "The case after the last PASS or FAIL line hung, possibly "
                  "because the simulated clock stopped.")
            return 1


if __name__ == "__main__":
    sys.exit(main())
