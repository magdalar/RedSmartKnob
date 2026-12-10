#pragma once

#include <cstdint>
#include <cstring>
#include <map>
#include <vector>

namespace esphome {

// Test stand-in for ESPHome's preferences: values kept in memory by key, as
// if in flash. Tests clear `stored` to wipe them and read `syncs`.
class ESPPreferences;

class ESPPreferenceObject {
 public:
  ESPPreferenceObject() = default;
  ESPPreferenceObject(ESPPreferences* prefs, uint32_t key)
      : prefs_(prefs), key_(key) {}

  template <typename T>
  bool save(const T* src) {
    return save(reinterpret_cast<const uint8_t*>(src), sizeof(T));
  }
  template <typename T>
  bool load(T* dest) {
    return load(reinterpret_cast<uint8_t*>(dest), sizeof(T));
  }
  bool save(const uint8_t* src, size_t len);
  bool load(uint8_t* dest, size_t len);

 private:
  ESPPreferences* prefs_{nullptr};
  uint32_t key_{0};
};

class ESPPreferences {
 public:
  std::map<uint32_t, std::vector<uint8_t>> stored;
  int syncs{0};

  template <typename T>
  ESPPreferenceObject make_preference(uint32_t key) {
    return ESPPreferenceObject(this, key);
  }
  bool sync() {
    syncs++;
    return true;
  }
};

inline bool ESPPreferenceObject::save(const uint8_t* src, size_t len) {
  if (prefs_ == nullptr) return false;
  prefs_->stored[key_].assign(src, src + len);
  return true;
}

inline bool ESPPreferenceObject::load(uint8_t* dest, size_t len) {
  if (prefs_ == nullptr) return false;
  auto it = prefs_->stored.find(key_);
  if (it == prefs_->stored.end() || it->second.size() != len) return false;
  std::memcpy(dest, it->second.data(), len);
  return true;
}

inline ESPPreferences* global_preferences = new ESPPreferences();

}  // namespace esphome
