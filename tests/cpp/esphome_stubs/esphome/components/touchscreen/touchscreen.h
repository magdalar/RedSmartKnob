#pragma once

// Test stand-in for ESPHome's Touchscreen: its triggers and listeners record
// what they were given, in order, in `events`.

#include <cstdint>
#include <string>
#include <vector>

namespace esphome::touchscreen {

static const uint8_t STATE_PRESSED = 0x01;
static const uint8_t STATE_UPDATED = 0x02;

struct TouchPoint {
  uint8_t id;
  int16_t x_raw{0}, y_raw{0}, z_raw{0};
  uint16_t x_prev{0}, y_prev{0};
  uint16_t x_org{0}, y_org{0};
  uint16_t x{0}, y{0};
  int8_t state{0};
};

using TouchPoints_t = std::vector<TouchPoint>;

class TouchListener {
 public:
  virtual ~TouchListener() = default;
  virtual void touch(TouchPoint) {}
  virtual void update(const TouchPoints_t&) {}
  virtual void release() {}
};

// What a trigger or listener saw: its name and the points.
struct Event {
  std::string what;
  TouchPoints_t points;
};

template <typename... Ts>
class Trigger {
 public:
  explicit Trigger(std::vector<Event>* events, std::string name)
      : events_(events), name_(std::move(name)) {}
  void trigger(const Ts&... x) { events_->push_back({name_, points(x...)}); }

 private:
  static TouchPoints_t points() { return {}; }
  static TouchPoints_t points(const TouchPoints_t& p) { return p; }
  static TouchPoints_t points(const TouchPoint& p, const TouchPoints_t&) {
    return {p};
  }
  std::vector<Event>* events_;
  std::string name_;
};

class Touchscreen {
 public:
  std::vector<Event> events;

  Trigger<TouchPoint, TouchPoints_t>* get_touch_trigger() {
    return &touch_trigger_;
  }
  Trigger<TouchPoints_t>* get_update_trigger() { return &update_trigger_; }
  Trigger<>* get_release_trigger() { return &release_trigger_; }
  void register_listener(TouchListener* listener) {
    touch_listeners_.push_back(listener);
  }

 protected:
  Trigger<TouchPoint, TouchPoints_t> touch_trigger_{&events, "on_touch"};
  Trigger<TouchPoints_t> update_trigger_{&events, "on_update"};
  Trigger<> release_trigger_{&events, "on_release"};
  std::vector<TouchListener*> touch_listeners_;
};

}  // namespace esphome::touchscreen
