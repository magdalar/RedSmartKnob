#pragma once

// Dev builds only (dev_tools.yaml): GET /screenshot.bmp returns what LVGL is
// showing, the active screen with the top layer drawn over it, as a 24-bit BMP.
//
// It's LVGL's picture, before the display driver: it doesn't show the
// panel's rotation (the "Screen Rotation" setting), colour order or backlight.
//
// The snapshots are rendered in the main loop (LVGL isn't thread-safe) into
// LVGL's heap, which is PSRAM on the devices: ~0.8 MB for 360x360, freed when
// the request ends. The HTTP task then streams the BMP from them.
//
// Needs LV_USE_SNAPSHOT (dev_tools.yaml sets it). Only on ESP32: the host
// build has no HTTP server, and its tests take screenshots from Xvfb.

#if defined(USE_ESP32) && LV_USE_SNAPSHOT

#include <cstring>
#include <functional>

#include "esphome/components/web_server_base/web_server_base.h"
#include "esphome/core/application.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "lvgl.h"

namespace screenshot {

class ScreenshotHandler : public AsyncWebHandler {
 public:
  ScreenshotHandler() { this->done_ = xSemaphoreCreateBinary(); }

  bool canHandle(AsyncWebServerRequest *request) const override {
    char buf[AsyncWebServerRequest::URL_BUF_SIZE];
    return request->method() == HTTP_GET && request->url_to(buf) == "/screenshot.bmp";
  }

  void handleRequest(AsyncWebServerRequest *request) override {
    lv_draw_buf_t *screen = nullptr, *top = nullptr;
    this->in_main_loop_([&] {
      // ARGB8888 for both: ESPHome's LVGL can't draw into XRGB8888
      // (LV_DRAW_SW_SUPPORT_XRGB8888 is off).
      screen = lv_snapshot_take(lv_screen_active(), LV_COLOR_FORMAT_ARGB8888);
      top = lv_snapshot_take(lv_layer_top(), LV_COLOR_FORMAT_ARGB8888);
    });
    if (screen != nullptr)
      ESP_LOGD("screenshot", "screen %ux%u cf %u stride %u; top %s cf %u stride %u", screen->header.w,
               screen->header.h, screen->header.cf, screen->header.stride, top ? "yes" : "no",
               top ? top->header.cf : 0, top ? top->header.stride : 0);
    if (screen == nullptr) {
      this->free_(screen, top);
      request->send(500, "text/plain", "Snapshot failed (out of memory?)");
      return;
    }
    this->send_bmp_(*request, screen, top);
    this->free_(screen, top);
  }

  bool isRequestHandlerTrivial() const override { return false; }

 protected:
  static void put16(uint8_t *p, uint16_t v) {
    p[0] = v;
    p[1] = v >> 8;
  }
  static void put32(uint8_t *p, uint32_t v) {
    for (int i = 0; i < 4; i++)
      p[i] = v >> (8 * i);
  }

  void send_bmp_(httpd_req_t *r, const lv_draw_buf_t *screen, const lv_draw_buf_t *top) {
    const uint32_t w = screen->header.w, h = screen->header.h;
    const uint32_t row_bytes = (w * 3 + 3) & ~3u;  // BMP rows are padded to 4 bytes
    uint8_t header[54] = {'B', 'M'};
    put32(header + 2, 54 + row_bytes * h);
    put32(header + 10, 54);  // pixel data offset
    put32(header + 14, 40);  // BITMAPINFOHEADER
    put32(header + 18, w);
    put32(header + 22, h);  // positive: rows bottom-up
    put16(header + 26, 1);
    put16(header + 28, 24);
    put32(header + 34, row_bytes * h);

    httpd_resp_set_type(r, "image/bmp");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    // Don't leave a proxy holding an idle connection the server will drop.
    httpd_resp_set_hdr(r, "Connection", "close");
    httpd_resp_send_chunk(r, reinterpret_cast<const char *>(header), sizeof(header));

    std::unique_ptr<uint8_t[]> row(new uint8_t[row_bytes]());
    bool same_size = top != nullptr && top->header.w == w && top->header.h == h;
    for (int32_t y = h - 1; y >= 0; y--) {
      // LVGL's 32-bit formats are B, G, R, A in memory, as BMP wants.
      const uint8_t *s = screen->data + y * screen->header.stride;
      const uint8_t *t = same_size ? top->data + y * top->header.stride : nullptr;
      for (uint32_t x = 0; x < w; x++) {
        for (int c = 0; c < 3; c++) {
          uint32_t v = s[4 * x + c];
          if (t != nullptr) {
            uint32_t a = t[4 * x + 3];
            v = (t[4 * x + c] * a + v * (255 - a)) / 255;
          }
          row[3 * x + c] = v;
        }
      }
      if (httpd_resp_send_chunk(r, reinterpret_cast<const char *>(row.get()), row_bytes) != ESP_OK)
        return;  // the client went away
    }
    httpd_resp_send_chunk(r, nullptr, 0);
  }

  void free_(lv_draw_buf_t *screen, lv_draw_buf_t *top) {
    this->in_main_loop_([&] {
      if (screen != nullptr)
        lv_draw_buf_destroy(screen);
      if (top != nullptr)
        lv_draw_buf_destroy(top);
    });
  }

  // As in settings_web.h: run f in the main loop and wait for it.
  void in_main_loop_(std::function<void()> &&f) {
    SemaphoreHandle_t done = this->done_;
    esphome::App.scheduler.set_timeout(static_cast<const void *>(this), 0, [f = std::move(f), done]() {
      f();
      xSemaphoreGive(done);
    });
    xSemaphoreTake(done, portMAX_DELAY);
  }

  SemaphoreHandle_t done_;
};

inline void start_screenshot_web() {
  auto *base = esphome::web_server_base::global_web_server_base;
  base->add_handler(new ScreenshotHandler());  // NOLINT(cppcoreguidelines-owning-memory)
  base->init();
}

}  // namespace screenshot

#else

namespace screenshot {
inline void start_screenshot_web() {}
}  // namespace screenshot

#endif
