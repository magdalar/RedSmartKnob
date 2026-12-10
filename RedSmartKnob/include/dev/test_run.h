#pragma once

// Dev builds only (dev_tools.yaml): a test run holding the knob.
//
// While held, the knob keeps Home Assistant out, so it can't push real states
// over the tests' fake ones or act on the knob's HA actions. Only HA: other
// API clients (another test client, `esphome logs`) can still connect. A
// connection whose hello says "Home Assistant" is closed and its address
// remembered; later connections from that address are closed as they open,
// before their hello, which HA takes as a failed connection and backs off.
// Unless the tests connect from that address too: then each connection is
// closed only once its hello says it's HA.
//
// Taking the hold saves the knob's settings (settings_transfer.h) on the
// knob. Recovering puts them back and lets HA in again. Both the hold and the
// saved settings survive restarts (each test restarts the knob), so a run
// that dies leaves the knob held until something recovers it: the next test
// run, the test_recover action, or the /test page (test_run_web.h). HA is
// never let back in to a knob still set up for tests.

#include <array>
#include <cstring>
#include <string>

#include "esphome/components/api/api_server.h"
#include "esphome/components/json/json_util.h"
#include "esphome/core/preferences.h"
#include "settings_transfer.h"

namespace redsmartknob::test_run {

static constexpr const char* TAG = "test_run";
static constexpr const char* TEST_CLIENT = "red-smart-knob tests";
static constexpr const char* HOME_ASSISTANT = "Home Assistant";

using Address = std::array<char, 48>;
static_assert(esphome::socket::SOCKADDR_STR_LEN <= 48,
              "Address too short for a peer address");
static constexpr size_t MAX_BLOCKED = 4;
// The saved settings go in chunks: the host build's preferences hold at most
// 255 bytes each.
static constexpr size_t CHUNK = 240;
static constexpr size_t CHUNKS = 18;
static constexpr size_t SETTINGS_SIZE = CHUNK * CHUNKS;
static constexpr uint32_t PREF_KEY = 0x7e57c0de;

struct State {
  bool holding;
  Address blocked[MAX_BLOCKED];  // HA's addresses, most recent first
  Address tests;                 // where the tests connect from
};
struct Chunk {
  char data[CHUNK];
};

inline State& state() {
  static State s{};
  return s;
}

// The knob's settings when the hold began (JSON), NUL-terminated.
inline std::array<char, SETTINGS_SIZE + 1>& settings() {
  static std::array<char, SETTINGS_SIZE + 1> s{};
  return s;
}

inline esphome::ESPPreferenceObject& state_pref() {
  static esphome::ESPPreferenceObject p =
      esphome::global_preferences->make_preference<State>(PREF_KEY);
  return p;
}

inline esphome::ESPPreferenceObject& chunk_pref(size_t i) {
  static std::array<esphome::ESPPreferenceObject, CHUNKS> prefs;
  static bool made = false;
  if (!made) {
    for (size_t j = 0; j < CHUNKS; j++)
      prefs[j] =
          esphome::global_preferences->make_preference<Chunk>(PREF_KEY + 1 + j);
    made = true;
  }
  return prefs[i];
}

// At boot (dev_tools.yaml).
inline void load() {
  if (!state_pref().load(&state())) state() = State{};
  settings().fill(0);
  if (!state().holding) return;
  for (size_t i = 0; i < CHUNKS; i++) {
    Chunk c{};
    if (!chunk_pref(i).load(&c)) break;
    memcpy(settings().data() + i * CHUNK, c.data, CHUNK);
  }
}

inline void save(bool with_settings = false) {
  state_pref().save(&state());
  if (with_settings) {
    for (size_t i = 0; i < CHUNKS; i++) {
      Chunk c{};
      memcpy(c.data, settings().data() + i * CHUNK, CHUNK);
      chunk_pref(i).save(&c);
    }
  }
  esphome::global_preferences->sync();
}

inline bool starts_with(const char* s, const char* prefix) {
  return s != nullptr && strncmp(s, prefix, strlen(prefix)) == 0;
}

inline bool is_test_client(const char* name) {
  return starts_with(name, TEST_CLIENT);
}

inline bool is_blocked(const char* peer) {
  for (const auto& a : state().blocked)
    if (a[0] != 0 && strcmp(a.data(), peer) == 0) return true;
  return false;
}

inline void block(const char* peer) {
  if (is_blocked(peer)) return;
  for (size_t i = MAX_BLOCKED - 1; i > 0; i--)
    state().blocked[i] = state().blocked[i - 1];
  state().blocked[0] = Address{};
  strncpy(state().blocked[0].data(), peer, state().blocked[0].size() - 1);
  save();
}

// While held: close HA's connections, learning its address from its hello.
// Run often (dev_tools.yaml's interval).
inline void keep_ha_out() {
  if (!state().holding) return;
  for (const auto& conn : esphome::api::global_api_server->active_clients()) {
    if (conn == nullptr || conn->is_marked_for_removal()) continue;
    std::array<char, esphome::socket::SOCKADDR_STR_LEN> buf{};
    const char* peer = conn->get_peername_to(buf);
    const char* name = conn->get_name();
    if (is_test_client(name)) {
      if (strcmp(state().tests.data(), peer) != 0) {
        state().tests = Address{};
        strncpy(state().tests.data(), peer, state().tests.size() - 1);
        save();
      }
      continue;
    }
    if (starts_with(name, HOME_ASSISTANT))
      block(peer);
    else if (!is_blocked(peer) || strcmp(state().tests.data(), peer) == 0)
      continue;  // not HA's, or the tests' too: wait for its hello
    // Before its hello, a connection's name is its address.
    bool named = name != nullptr && name[0] != 0 && strcmp(name, peer) != 0;
    ESP_LOGW(TAG, "Test run in progress: closing API connection from %s (%s)",
             peer, named ? name : "before its hello");
    conn->on_fatal_error();
  }
}

// Take the hold. Saves the knob's settings, unless it is already held (a run
// that died): then the settings saved then are the ones to go back to.
inline bool hold() {
  if (state().holding) {
    ESP_LOGW(TAG,
             "Already held (by a run that didn't recover): keeping the "
             "settings saved then");
    return true;
  }
  auto json = esphome::json::build_json(
      [](JsonObject root) { settings_transfer::export_settings(root); });
  if (json.size() >= SETTINGS_SIZE) {
    ESP_LOGE(TAG, "Settings too large to save (%u bytes)",
             (unsigned)json.size());
    return false;
  }
  state() = State{};
  settings().fill(0);
  memcpy(settings().data(), json.c_str(), json.size());
  state().holding = true;
  save(true);
  ESP_LOGI(TAG, "Test run holds the knob; settings saved (%u bytes)",
           (unsigned)json.size());
  return true;
}

// Put the saved settings back and let HA in again. The result is the import's.
inline settings_transfer::ImportResult recover() {
  settings_transfer::ImportResult result;
  if (!state().holding) {
    result.error = "no test run holds the knob";
    return result;
  }
  result = settings_transfer::import_settings(std::string(settings().data()));
  if (!result.ok) {
    ESP_LOGE(TAG, "Couldn't put the saved settings back (%s): still held",
             result.error.c_str());
    return result;
  }
  state() = State{};
  settings().fill(0);
  save(true);
  ESP_LOGI(
      TAG,
      "Test run ended: settings put back, Home Assistant may connect again");
  return result;
}

// What the hold looks like, for the /test page and the tests.
inline void to_json(JsonObject root) {
  root["holding"] = state().holding;
  JsonArray blocked = root["blocked"].to<JsonArray>();
  for (const auto& a : state().blocked)
    if (a[0] != 0) blocked.add(a.data());
  if (state().holding) {
    JsonDocument saved =
        esphome::json::parse_json(std::string(settings().data()));
    root["saved_settings"] = saved;
  }
}

}  // namespace redsmartknob::test_run
