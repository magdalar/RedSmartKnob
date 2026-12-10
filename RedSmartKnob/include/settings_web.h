#pragma once

// Settings import/export over HTTP, on the server the captive portal already
// links in (web_server_base). No full web_server UI, just:
//
//   GET  /settings       a small page to download or upload the settings file
//   GET  /settings.json  the settings (settings_transfer.h)
//   POST /settings.json  import them; answers with what changed (JSON)
//
// Requests run in the HTTP server's own task, so the export and import are
// handed to the main loop and the request waits for them.
// Cross-origin browser requests are refused by web_server_base's middleware.

#include <memory>
#include <string>

#include "esphome/components/web_server_base/web_server_base.h"
#include "esphome/core/application.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "settings_transfer.h"

namespace redsmartknob::settings_transfer {

static const char SETTINGS_PAGE[] = R"HTML(<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Knob settings</title>
<style>body{font:16px system-ui,sans-serif;max-width:36em;margin:2em auto;padding:0 1em}
button,a.b{font:inherit;padding:.5em 1em;margin:.25em 0;display:inline-block}
pre{white-space:pre-wrap;background:#8882;padding:.5em}</style></head>
<body><h1>Knob settings</h1>
<p><a class="b" id="dl" href="/settings.json">Download settings</a></p>
<p><input type="file" id="f" accept=".json,application/json"> <button id="up">Import</button></p>
<pre id="out"></pre>
<script>
const out=document.getElementById('out');
fetch('/settings.json').then(r=>r.json()).then(j=>{
  document.getElementById('dl').download=j.device+'-settings.json';});
document.getElementById('up').onclick=async()=>{
  const f=document.getElementById('f').files[0];
  if(!f){out.textContent='Choose a settings file first.';return;}
  out.textContent='Importing...';
  try{
    const r=await fetch('/settings.json',{method:'POST',headers:{'Content-Type':'application/json'},body:await f.text()});
    const j=await r.json();
    out.textContent=j.ok?('Changed: '+(j.changed.join(', ')||'nothing')+
      (j.unknown.length?'\nNot on this knob: '+j.unknown.join(', '):'')+
      (j.invalid.length?'\nInvalid values, skipped: '+j.invalid.join(', '):'')+
      (j.renamed.length?'\nRenamed since: '+j.renamed.join(', '):'')+
      (j.missing.length?'\nNot in the file, left as they were: '+j.missing.join(', '):'')):('Not imported: '+j.error);
  }catch(e){out.textContent='Failed: '+e;}
};
</script></body></html>
)HTML";

class SettingsWebHandler : public AsyncWebHandler {
 public:
  // Largest settings file accepted. An export is ~2 KB.
  static constexpr size_t MAX_BODY = 16 * 1024;

  SettingsWebHandler() { this->done_ = xSemaphoreCreateBinary(); }

  bool canHandle(AsyncWebServerRequest* request) const override {
    char buf[AsyncWebServerRequest::URL_BUF_SIZE];
    auto url = request->url_to(buf);
    if (request->method() == HTTP_GET)
      return url == "/settings" || url == "/settings.json";
    return request->method() == HTTP_POST && url == "/settings.json";
  }

  void handleBody(AsyncWebServerRequest* request, uint8_t* data, size_t len,
                  size_t index, size_t total) override {
    if (index == 0) {
      this->body_.clear();
      this->too_big_ = total > MAX_BODY;
      if (!this->too_big_) this->body_.reserve(total);
    }
    if (!this->too_big_)
      this->body_.append(reinterpret_cast<const char*>(data), len);
  }

  void handleRequest(AsyncWebServerRequest* request) override {
    char buf[AsyncWebServerRequest::URL_BUF_SIZE];
    auto url = request->url_to(buf);
    if (request->method() == HTTP_GET && url == "/settings") {
      request->send(200, "text/html", SETTINGS_PAGE);
      return;
    }
    if (request->method() == HTTP_GET) {
      std::string json;
      this->in_main_loop_([&json] {
        auto out = esphome::json::build_json(
            [](JsonObject root) { export_settings(root); });
        json.assign(out.c_str(), out.size());
      });
      request->send(request->beginResponse(200, "application/json", json));
      return;
    }
    // POST /settings.json
    std::string body = std::move(this->body_);
    this->body_.clear();
    if (this->too_big_) {
      this->too_big_ = false;
      request->send(413, "text/plain", "Settings file too large");
      return;
    }
    std::string json;
    this->in_main_loop_([&json, &body] {
      ImportResult result = import_settings(body);
      auto out = esphome::json::build_json(
          [&result](JsonObject root) { result.to_json(root); });
      json.assign(out.c_str(), out.size());
    });
    request->send(request->beginResponse(200, "application/json", json));
  }

  bool isRequestHandlerTrivial() const override { return false; }

 protected:
  // Run f in the main loop and wait until it has run (f may capture locals by
  // reference). One request at a time: the HTTP server has a single task.
  void in_main_loop_(std::function<void()>&& f) {
    SemaphoreHandle_t done = this->done_;
    esphome::App.scheduler.set_timeout(static_cast<const void*>(this), 0,
                                       [f = std::move(f), done]() {
                                         f();
                                         xSemaphoreGive(done);
                                       });
    xSemaphoreTake(done, portMAX_DELAY);
  }

  SemaphoreHandle_t done_;
  std::string body_;
  bool too_big_{false};
};

// Serve the settings page whenever the knob is on the network, not only while
// the captive portal is up. Call once, at boot.
inline void start_settings_web() {
  auto* base = esphome::web_server_base::global_web_server_base;
  // NOLINTNEXTLINE(cppcoreguidelines-owning-memory)
  base->add_handler(new SettingsWebHandler());
  base->init();
}

}  // namespace redsmartknob::settings_transfer
