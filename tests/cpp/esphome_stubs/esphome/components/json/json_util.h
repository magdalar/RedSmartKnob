#pragma once

// Test stand-in for ESPHome's json_util.h, on the real ArduinoJson.

#include <ArduinoJson.h>

#include <functional>
#include <string>

namespace esphome::json {

using json_build_t = std::function<void(JsonObject)>;

inline std::string build_json(const json_build_t& f) {
  JsonDocument doc;
  f(doc.to<JsonObject>());
  std::string out;
  serializeJson(doc, out);
  return out;
}

// Like ESPHome's: an unbound object when the text isn't JSON.
inline JsonDocument parse_json(const std::string& data) {
  JsonDocument doc;
  if (data.empty() || deserializeJson(doc, data)) return JsonObject();
  return doc;
}

}  // namespace esphome::json
