#pragma once

#include <cmath>

#include "esphome/core/entity_base.h"

namespace esphome::number {

class NumberTraits {
 public:
  float min{0}, max{100};
  float get_min_value() const { return min; }
  float get_max_value() const { return max; }
};

class Number;

class NumberCall {
 public:
  explicit NumberCall(Number* parent) : parent_(parent) {}
  NumberCall& set_value(float value) {
    value_ = value;
    return *this;
  }
  void perform();

 private:
  Number* parent_;
  float value_{NAN};
};

// Test stand-in: perform() sets the state and counts the call.
class Number : public EntityBase {
 public:
  float state{NAN};
  NumberTraits traits;
  int calls{0};
  NumberCall make_call() { return NumberCall(this); }
};

inline void NumberCall::perform() {
  parent_->state = value_;
  parent_->calls++;
}

}  // namespace esphome::number
