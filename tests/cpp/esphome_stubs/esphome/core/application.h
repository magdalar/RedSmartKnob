#pragma once

// Test stand-in for ESPHome's Application: the knob's name and its entities,
// which a test fills in and clears with App.reset().

#include <string>
#include <vector>

#include "esphome/components/light/light_state.h"
#include "esphome/components/number/number.h"
#include "esphome/components/select/select.h"
#include "esphome/components/switch/switch.h"
#include "esphome/components/text/text.h"
#include "esphome/core/entity_base.h"
#include "esphome/core/preferences.h"
#include "esphome/core/string_ref.h"

#define USE_NUMBER
#define USE_SELECT
#define USE_TEXT
#define USE_SWITCH
#define USE_LIGHT

namespace esphome {

class Application {
 public:
  std::string name{"knob-test"};
  std::vector<number::Number*> numbers;
  std::vector<select::Select*> selects;
  std::vector<text::Text*> texts;
  std::vector<switch_::Switch*> switches;
  std::vector<light::LightState*> lights;

  StringRef get_name() const { return StringRef(name); }
  const std::vector<number::Number*>& get_numbers() { return numbers; }
  const std::vector<select::Select*>& get_selects() { return selects; }
  const std::vector<text::Text*>& get_texts() { return texts; }
  const std::vector<switch_::Switch*>& get_switches() { return switches; }
  const std::vector<light::LightState*>& get_lights() { return lights; }

  void reset() { *this = Application(); }
};

inline Application App;

}  // namespace esphome
