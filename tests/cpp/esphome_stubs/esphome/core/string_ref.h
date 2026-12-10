#pragma once

#include <string>

namespace esphome {

// Test stand-in for ESPHome's StringRef: a view of a string owned elsewhere.
class StringRef {
 public:
  StringRef() = default;
  explicit StringRef(const std::string& s) : base_(s.c_str()) {}
  const char* c_str() const { return base_; }

 private:
  const char* base_{nullptr};
};

}  // namespace esphome
