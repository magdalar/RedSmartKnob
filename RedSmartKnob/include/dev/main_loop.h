#pragma once

// Dev builds only: for HTTP handlers (which run in the HTTP server's task) to
// do their work in the main loop, where entities and LVGL may be touched.

#ifdef USE_ESP32

#include <functional>

#include "esphome/core/application.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

namespace redsmartknob::dev {

// Run f in the main loop and wait until it has run (f may capture locals by
// reference). One call at a time per `key` (the HTTP server has one task).
inline void in_main_loop(const void* key, std::function<void()>&& f) {
  static SemaphoreHandle_t done = xSemaphoreCreateBinary();
  esphome::App.scheduler.set_timeout(key, 0, [f = std::move(f)]() {
    f();
    xSemaphoreGive(done);
  });
  xSemaphoreTake(done, portMAX_DELAY);
}

}  // namespace redsmartknob::dev

#endif
