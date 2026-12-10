#pragma once

// Dev builds only (dev_tools.yaml): touches made up by the API actions
// test_touch_press / test_touch_move / test_touch_release, delivered as the
// touchscreen delivers real ones. The YAML on_touch / on_release actions run,
// and LVGL sees a pointer, so a test can tap and swipe a real device.
//
// Coordinates are the touchscreen's (the screen's, after calibration and
// rotation), as `touch.x` / `touch.y` in on_touch.

#include <vector>

#include "esphome/components/touchscreen/touchscreen.h"

namespace redsmartknob::touch_inject {

using esphome::touchscreen::TouchListener;
using esphome::touchscreen::TouchPoint;
using esphome::touchscreen::TouchPoints_t;
using esphome::touchscreen::Touchscreen;

// The touchscreen's listeners (LVGL's among them) are protected. A pointer to
// the member, named through a subclass, reaches them without a cast.
struct ListenerAccess : Touchscreen {
  static std::vector<TouchListener*>& of(Touchscreen* ts) {
    return ts->*(&ListenerAccess::touch_listeners_);
  }
};

struct State {
  bool pressed{false};
  TouchPoint point{};
};

inline State& state() {
  static State s;
  return s;
}

inline void deliver(Touchscreen* ts, bool first) {
  TouchPoints_t points{state().point};
  ts->get_update_trigger()->trigger(points);
  for (auto* l : ListenerAccess::of(ts)) l->update(points);
  if (first) {
    ts->get_touch_trigger()->trigger(state().point, points);
    for (auto* l : ListenerAccess::of(ts)) l->touch(state().point);
  }
}

inline void set_point(int x, int y) {
  auto& p = state().point;
  p.x_prev = p.x;
  p.y_prev = p.y;
  p.x = p.x_raw = x;
  p.y = p.y_raw = y;
}

inline void press(Touchscreen* ts, int x, int y) {
  bool first = !state().pressed;
  if (first) {
    state().point = TouchPoint{};
    state().point.x_org = x;
    state().point.y_org = y;
  }
  set_point(x, y);
  state().point.state = first ? esphome::touchscreen::STATE_PRESSED
                              : esphome::touchscreen::STATE_UPDATED;
  state().pressed = true;
  deliver(ts, first);
}

inline void move(Touchscreen* ts, int x, int y) {
  if (!state().pressed) {
    press(ts, x, y);
    return;
  }
  set_point(x, y);
  state().point.state = esphome::touchscreen::STATE_UPDATED;
  deliver(ts, false);
}

inline void release(Touchscreen* ts) {
  if (!state().pressed) return;
  state().pressed = false;
  TouchPoints_t none;
  ts->get_update_trigger()->trigger(none);
  for (auto* l : ListenerAccess::of(ts)) l->update(none);
  ts->get_release_trigger()->trigger();
  for (auto* l : ListenerAccess::of(ts)) l->release();
}

}  // namespace redsmartknob::touch_inject
