#pragma once

#include "esphome/core/defines.h"

#ifdef USE_WIFI
#include "esphome/components/wifi/wifi_component.h"
#endif

namespace redsmartknob {

// Whether the knob is on the network. A build without Wi-Fi (the host test
// build) counts as always on it.
inline bool network_connected() {
#ifdef USE_WIFI
  return esphome::wifi::global_wifi_component != nullptr &&
         esphome::wifi::global_wifi_component->is_connected();
#else
  return true;
#endif
}

}  // namespace redsmartknob
