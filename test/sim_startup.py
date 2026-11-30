#!/usr/bin/env python3
"""Host simulation of the sketch's startup and pairing logic.

Extracts readStableWater(), onMatterEvent(), and waitForCommissioning()
from the sketch, compiles them with mocks for the clock, the probe,
Matter, and ESP.restart(), and runs scripted cases. No board is needed.

Usage: python3 test/sim_startup.py   (needs a C++17 compiler as `c++`)
"""

import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKETCH = ROOT / "firmware/water_level_matter/water_level_matter.ino"
FUNCTIONS = ["bool readStableWater() {", "void onMatterEvent(", "void waitForCommissioning() {"]

MOCKS = r"""
#include <atomic>
#include <cstdint>
#include <cstdio>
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

struct { template <class... A> void printf(const char *, A...) {} void println(const char *) {} } Serial;
struct Str { std::string v; const char *c_str() const { return v.c_str(); } };
struct {
  bool commissioned = false;
  bool isStackStarted() { return true; }
  bool isDeviceCommissioned() { return commissioned; }
  Str getManualPairingCode() { return {"x"}; }
  Str getOnboardingQRCodeUrl() { return {"x"}; }
} Matter;
struct Restart {};
struct { void restart() { throw Restart{}; } } ESP;
const uint8_t LED_PIN = 0;
const int LOW = 0;
void digitalWrite(int, int) {}
void updateWaterState() {}

const uint32_t DEBOUNCE_MS = 3000;
const uint32_t STARTUP_STABLE_MAX_MS = 30000;
const uint32_t PAIRING_CLOSED_RESTART_MS = 10000;
std::atomic<bool> pairingWindowOpen{true};
std::atomic<bool> pairingSessionActive{false};
"""

CASES = r"""
int fails = 0;

void stable(const char *name, std::function<bool(uint32_t)> p, bool expect) {
  now_ms = 0;
  tick = nullptr;
  probe = p;
  bool r = readStableWater();
  bool ok = r == expect;
  printf("%-62s %s  %s at %u ms\n", name, ok ? "PASS" : "FAIL", r ? "wet" : "dry", now_ms);
  fails += !ok;
}

const int OPEN = MATTER_COMMISSIONING_WINDOW_OPEN;
const int CLOSED = MATTER_COMMISSIONING_WINDOW_CLOSED;
const int START = MATTER_COMMISSIONING_SESSION_STARTED;
const int STOP = MATTER_COMMISSIONING_SESSION_STOPPED;
const int DONE = -1;  // commissioning complete

// Thrown when the simulated time passes SIM_LIMIT_MS. A sketch that never
// restarts and never commissions would otherwise wait forever.
struct Timeout {};
const uint32_t SIM_LIMIT_MS = 3600000;

// Runs waitForCommissioning() with a timeline of events.
// Returns the restart time, or 0 if commissioning completed or the
// simulation reached SIM_LIMIT_MS.
uint32_t pair(std::multimap<uint32_t, int> timeline) {
  now_ms = 0;
  pairingWindowOpen = true;
  pairingSessionActive = false;
  Matter.commissioned = false;
  tick = [&](uint32_t t) {
    if (t > SIM_LIMIT_MS) {
      throw Timeout{};
    }
    auto range = timeline.equal_range(t);
    for (auto i = range.first; i != range.second; ++i) {
      if (i->second == DONE) {
        Matter.commissioned = true;
      } else {
        onMatterEvent((matterEvent_t)i->second, nullptr);
      }
    }
  };
  uint32_t r = 0;
  try {
    waitForCommissioning();
  } catch (Restart &) {
    r = now_ms;
  } catch (Timeout &) {
    r = 0;
  }
  tick = nullptr;
  return r;
}

// lo == hi == 0 means "no restart expected".
void check(const char *name, uint32_t r, uint32_t lo, uint32_t hi) {
  bool ok = (lo == 0 && hi == 0) ? r == 0 : (r >= lo && r <= hi);
  printf("%-62s %s  %s %u ms\n", name, ok ? "PASS" : "FAIL", r ? "restart at" : "no restart", r);
  fails += !ok;
}

int main() {
  stable("startup: stable wet", [](uint32_t) { return true; }, true);
  stable("startup: stable dry", [](uint32_t) { return false; }, false);
  stable("startup: 1.2 s dry / 0.8 s wet cycle", [](uint32_t t) { return (t % 2000) >= 1200; }, true);
  stable("startup: wet, 100 ms dry pulse every 2.9 s", [](uint32_t t) { return (t % 2900) >= 100; }, true);
  stable("startup: wet, dry pulse at the 30 s timeout",
         [](uint32_t t) { return !(t >= 29900 && t < 30100) && (t % 2900) >= 100; }, true);
  stable("startup: wet pulse, then stable dry", [](uint32_t t) { return t < 500; }, false);

  // 15 min window; restart 10 s after it closes, plus the 500 ms log delay.
  const uint32_t W = 900000;
  check("pairing: window expires, nobody pairs", pair({{W, CLOSED}}), W + 10000, W + 10700);
  check("pairing: window closes, session starts 50 ms later, done",
        pair({{60000, CLOSED}, {60050, START}, {90000, DONE}}), 0, 0);
  check("pairing: failed attempt reopens window without STOPPED",
        pair({{60000, START}, {61000, CLOSED}, {70000, OPEN}, {W, CLOSED}}), W + 10000, W + 10700);
  check("pairing: failed attempt, then a retry succeeds",
        pair({{60000, START}, {61000, CLOSED}, {70000, OPEN}, {100000, START}, {100050, CLOSED}, {130000, DONE}}),
        0, 0);
  check("pairing: last attempt fails, STOPPED, window stays closed",
        pair({{60000, START}, {61000, CLOSED}, {70000, STOP}}), 80000, 80700);

  printf("%d failure(s)\n", fails);
  return fails;
}
"""


def extract(source: str, signature: str) -> str:
    """Returns the function that starts with `signature`, up to its closing brace at column 0."""
    start = source.index(signature)
    end = source.index("\n}\n", start) + 3
    return source[start:end]


def main() -> int:
    source = SKETCH.read_text()
    code = MOCKS + "".join(extract(source, f) for f in FUNCTIONS) + CASES
    with tempfile.TemporaryDirectory() as tmp:
        cpp = pathlib.Path(tmp) / "sim.cpp"
        exe = pathlib.Path(tmp) / "sim"
        cpp.write_text(code)
        subprocess.run(["c++", "-std=c++17", "-Wall", "-o", str(exe), str(cpp)], check=True)
        return subprocess.run([str(exe)]).returncode


if __name__ == "__main__":
    sys.exit(main())
