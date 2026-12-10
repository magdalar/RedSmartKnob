#pragma once

#include "esphome/core/entity_base.h"

namespace esphome::switch_ {

// Test stand-in: turn_on() / turn_off() set the state and count the call.
class Switch : public EntityBase {
 public:
  bool state{false};
  int calls{0};
  void turn_on() {
    state = true;
    calls++;
  }
  void turn_off() {
    state = false;
    calls++;
  }
};

}  // namespace esphome::switch_
