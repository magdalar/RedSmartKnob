#pragma once

// Test stand-in for ESPHome's API server: a list of client connections, each
// with a peer address and a client name, that a test fills in.

#include <cstring>
#include <span>
#include <string>
#include <vector>

namespace esphome {

namespace socket {
static constexpr size_t SOCKADDR_STR_LEN = 46;  // INET6_ADDRSTRLEN
}  // namespace socket

namespace api {

class APIConnection {
 public:
  APIConnection(std::string peer, std::string name)
      : peer(std::move(peer)), name(std::move(name)) {}

  std::string peer, name;
  bool removed{false};  // closed by on_fatal_error()

  bool is_marked_for_removal() const { return removed; }
  void on_fatal_error() { removed = true; }
  const char* get_name() const { return name.c_str(); }
  const char* get_peername_to(
      std::span<char, socket::SOCKADDR_STR_LEN> buf) const {
    std::strncpy(buf.data(), peer.c_str(), buf.size() - 1);
    return buf.data();
  }
};

class APIServer {
 public:
  std::vector<APIConnection*> clients;
  const std::vector<APIConnection*>& active_clients() const { return clients; }
};

inline APIServer* global_api_server = new APIServer();

}  // namespace api
}  // namespace esphome
