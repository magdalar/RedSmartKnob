#pragma once

// Dev builds only (dev_tools.yaml): while a test run holds the knob, API
// connections from any address but the tests' are closed as they open, before
// their hello, so Home Assistant can't push real states over the fake ones or
// act on the knob's HA actions. To HA it looks like a failed connection, so it
// backs off rather than reconnecting in a tight loop. The tests' clients say
// "red-smart-knob tests" in their hello (tests/real_device.py).

#include <array>
#include <cstring>

#include "esphome/components/api/api_server.h"

namespace test_clients {

static constexpr const char *TEST_CLIENT = "red-smart-knob tests";
// The type of the test_run_address global in dev_tools.yaml (spelt out there:
// globals are declared before this file is included).
using Address = std::array<char, 48>;
static_assert(esphome::socket::SOCKADDR_STR_LEN <= 48, "Address too short for a peer address");

inline bool is_test_client(const char *name) {
  return name != nullptr && strncmp(name, TEST_CLIENT, strlen(TEST_CLIENT)) == 0;
}

// The address the tests connect from: that of a connected test client.
inline bool test_address(Address &out) {
  for (const auto &conn : esphome::api::global_api_server->active_clients()) {
    if (conn == nullptr || !is_test_client(conn->get_name()))
      continue;
    std::array<char, esphome::socket::SOCKADDR_STR_LEN> buf{};
    const char *peer = conn->get_peername_to(buf);
    strncpy(out.data(), peer, out.size() - 1);
    out[out.size() - 1] = 0;
    return true;
  }
  return false;
}

// Close every connection from another address. Returns how many.
inline int drop_others(const Address &allowed) {
  int dropped = 0;
  for (const auto &conn : esphome::api::global_api_server->active_clients()) {
    if (conn == nullptr || conn->is_marked_for_removal())
      continue;
    std::array<char, esphome::socket::SOCKADDR_STR_LEN> buf{};
    const char *peer = conn->get_peername_to(buf);
    if (strcmp(peer, allowed.data()) == 0)
      continue;
    ESP_LOGW("test_clients", "Test run in progress: closing API connection from %s", peer);
    conn->on_fatal_error();
    dropped++;
  }
  return dropped;
}

}  // namespace test_clients
