#pragma once

// Dev builds only (dev_tools.yaml): the test-run hold (test_run.h) over HTTP,
// for a person: check whether a test run holds the knob, and recover it when
// one died without letting go. ESP32 only (the host build has no HTTP server).
//
//   GET  /test             a page: the hold, HA's blocked addresses, Recover
//   GET  /test/state.json  the same as JSON, with the saved settings
//   POST /test/recover     put the saved settings back and let HA in again

#ifdef USE_ESP32

#include "esphome/components/web_server_base/web_server_base.h"
#include "main_loop.h"
#include "test_run.h"

namespace redsmartknob::test_run {

static const char TEST_PAGE[] = R"HTML(<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Knob test run</title>
<style>body{font:16px system-ui,sans-serif;max-width:36em;margin:2em auto;padding:0 1em}
button{font:inherit;padding:.5em 1em}pre{white-space:pre-wrap;background:#8882;padding:.5em}</style></head>
<body><h1>Knob test run</h1><p id="s">Checking...</p>
<p><button id="r" hidden>Recover: put the settings back and let Home Assistant in</button></p>
<pre id="out"></pre>
<script>
const s=document.getElementById('s'),r=document.getElementById('r'),out=document.getElementById('out');
async function load(){const j=await (await fetch('/test/state.json')).json();
  s.textContent=j.holding?('A test run holds this knob. Home Assistant is kept out'+
    (j.blocked.length?' ('+j.blocked.join(', ')+')':'')+'.'):'No test run holds this knob.';
  r.hidden=!j.holding;}
r.onclick=async()=>{out.textContent='Recovering...';
  const j=await (await fetch('/test/recover',{method:'POST'})).json();
  out.textContent=j.ok?('Settings changed back: '+(j.changed.join(', ')||'none')):('Failed: '+j.error);load();};
load();
</script></body></html>
)HTML";

class TestRunHandler : public AsyncWebHandler {
 public:
  bool canHandle(AsyncWebServerRequest* request) const override {
    char buf[AsyncWebServerRequest::URL_BUF_SIZE];
    auto url = request->url_to(buf);
    if (request->method() == HTTP_GET)
      return url == "/test" || url == "/test/state.json";
    return request->method() == HTTP_POST && url == "/test/recover";
  }

  void handleRequest(AsyncWebServerRequest* request) override {
    char buf[AsyncWebServerRequest::URL_BUF_SIZE];
    auto url = request->url_to(buf);
    if (url == "/test") {
      request->send(200, "text/html", TEST_PAGE);
      return;
    }
    std::string json;
    dev::in_main_loop(this, [&] {
      if (url == "/test/recover") {
        auto result = recover();
        auto out = esphome::json::build_json(
            [&](JsonObject root) { result.to_json(root); });
        json.assign(out.c_str(), out.size());
      } else {
        auto out =
            esphome::json::build_json([](JsonObject root) { to_json(root); });
        json.assign(out.c_str(), out.size());
      }
    });
    request->send(request->beginResponse(200, "application/json", json));
  }

  bool isRequestHandlerTrivial() const override { return false; }
};

inline void start_test_run_web() {
  auto* base = esphome::web_server_base::global_web_server_base;
  // NOLINTNEXTLINE(cppcoreguidelines-owning-memory)
  base->add_handler(new TestRunHandler());
  base->init();
}

}  // namespace redsmartknob::test_run

#else

namespace redsmartknob::test_run {
inline void start_test_run_web() {}
}  // namespace redsmartknob::test_run

#endif
