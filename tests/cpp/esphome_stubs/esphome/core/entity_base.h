#pragma once

// Test stand-in for ESPHome's EntityBase: just what the helpers in
// RedSmartKnob/include/ call, with the same names and signatures.

#include <algorithm>
#include <cstddef>
#include <cstring>
#include <string>

#include "esphome/core/log.h"

namespace esphome {

static constexpr size_t OBJECT_ID_MAX_LEN = 128;

enum EntityCategory {
  ENTITY_CATEGORY_NONE = 0,
  ENTITY_CATEGORY_CONFIG = 1,
  ENTITY_CATEGORY_DIAGNOSTIC = 2,
};

class EntityBase {
 public:
  // Tests set these directly. ESPHome derives the object id from the name.
  std::string object_id;
  EntityCategory entity_category{ENTITY_CATEGORY_CONFIG};
  bool internal{false};

  size_t write_object_id_to(char* buf, size_t buf_size) const {
    size_t len = std::min(object_id.size(), buf_size - 1);
    std::memcpy(buf, object_id.data(), len);
    buf[len] = 0;
    return len;
  }
  bool is_internal() const { return internal; }
  EntityCategory get_entity_category() const { return entity_category; }
};

}  // namespace esphome
