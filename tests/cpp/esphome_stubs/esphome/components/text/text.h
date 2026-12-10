#pragma once

#include <string>

#include "esphome/core/entity_base.h"

namespace esphome::text {

class TextTraits {
 public:
  int min_length{0}, max_length{255};
  int get_min_length() const { return min_length; }
  int get_max_length() const { return max_length; }
};

class Text;

class TextCall {
 public:
  explicit TextCall(Text* parent) : parent_(parent) {}
  TextCall& set_value(const std::string& value) {
    value_ = value;
    return *this;
  }
  void perform();

 private:
  Text* parent_;
  std::string value_;
};

// Test stand-in: perform() sets the state and counts the call.
class Text : public EntityBase {
 public:
  std::string state;
  TextTraits traits;
  int calls{0};
  TextCall make_call() { return TextCall(this); }
};

inline void TextCall::perform() {
  parent_->state = value_;
  parent_->calls++;
}

}  // namespace esphome::text
