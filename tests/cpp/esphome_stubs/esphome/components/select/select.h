#pragma once

#include <algorithm>
#include <string>
#include <vector>

#include "esphome/core/entity_base.h"
#include "esphome/core/string_ref.h"

namespace esphome::select {

class Select;

class SelectCall {
 public:
  explicit SelectCall(Select* parent) : parent_(parent) {}
  SelectCall& set_option(const char* option) {
    option_ = option;
    return *this;
  }
  void perform();

 private:
  Select* parent_;
  std::string option_;
};

// Test stand-in: options and the active one as strings; perform() sets the
// option and counts the call.
class Select : public EntityBase {
 public:
  std::vector<std::string> options;
  std::string active;  // empty: no state yet
  int calls{0};

  bool has_state() const { return !active.empty(); }
  StringRef current_option() const {
    return has_state() ? StringRef(active) : StringRef();
  }
  bool has_option(const std::string& option) const {
    return std::find(options.begin(), options.end(), option) != options.end();
  }
  SelectCall make_call() { return SelectCall(this); }
};

inline void SelectCall::perform() {
  parent_->active = option_;
  parent_->calls++;
}

}  // namespace esphome::select
