#pragma once

// Test stand-in for ESPHome's logging: the macros print nothing, but use
// their arguments as the real ones do.

namespace esphome {
template <typename... Ts>
inline void stub_log(const char*, const char*, const Ts&...) {}
}  // namespace esphome

#define ESP_LOGE(tag, ...) ::esphome::stub_log(tag, __VA_ARGS__)
#define ESP_LOGW(tag, ...) ::esphome::stub_log(tag, __VA_ARGS__)
#define ESP_LOGI(tag, ...) ::esphome::stub_log(tag, __VA_ARGS__)
#define ESP_LOGD(tag, ...) ::esphome::stub_log(tag, __VA_ARGS__)
