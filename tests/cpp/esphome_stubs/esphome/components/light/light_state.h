#pragma once

#include <cstdint>
#include <optional>

#include "esphome/core/entity_base.h"

namespace esphome::light {

enum class ColorCapability : uint8_t {
  ON_OFF = 1 << 0,
  BRIGHTNESS = 1 << 1,
  RGB = 1 << 5,
};

class LightTraits {
 public:
  uint8_t capabilities{0};
  bool supports_color_capability(ColorCapability c) const {
    return capabilities & static_cast<uint8_t>(c);
  }
};

class LightColorValues {
 public:
  bool on{false};
  float brightness{1}, red{1}, green{1}, blue{1};
  bool is_on() const { return on; }
  float get_brightness() const { return brightness; }
  float get_red() const { return red; }
  float get_green() const { return green; }
  float get_blue() const { return blue; }
};

class LightState;

class LightCall {
 public:
  explicit LightCall(LightState* parent) : parent_(parent) {}
  LightCall& set_state(bool on) {
    on_ = on;
    return *this;
  }
  LightCall& set_brightness(float b) {
    brightness_ = b;
    return *this;
  }
  LightCall& set_rgb(float r, float g, float b) {
    rgb_ = {r, g, b};
    return *this;
  }
  LightCall& set_transition_length(uint32_t ms) {
    transition_ = ms;
    return *this;
  }
  void perform();

  struct Rgb {
    float r, g, b;
  };
  std::optional<bool> on_;
  std::optional<float> brightness_;
  std::optional<Rgb> rgb_;
  std::optional<uint32_t> transition_;

 private:
  LightState* parent_;
};

// Test stand-in: perform() applies the call to remote_values at once and
// keeps it as last_call.
class LightState : public EntityBase {
 public:
  LightColorValues remote_values;
  LightTraits traits;
  int calls{0};
  std::optional<LightCall> last_call;

  LightTraits get_traits() { return traits; }
  LightCall make_call() { return LightCall(this); }
};

inline void LightCall::perform() {
  auto& v = parent_->remote_values;
  if (on_) v.on = *on_;
  if (brightness_) v.brightness = *brightness_;
  if (rgb_) {
    v.red = rgb_->r;
    v.green = rgb_->g;
    v.blue = rgb_->b;
  }
  parent_->calls++;
  parent_->last_call = *this;
}

}  // namespace esphome::light
