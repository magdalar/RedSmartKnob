#pragma once

// Helpers for the media browser spike (debug_browse_spike.yaml, issue #41).

#include <string>

#include "esphome/components/json/json_util.h"
#include "esphome/core/log.h"
#ifdef USE_ESP32
#include <esp_heap_caps.h>
#endif

static const char *const BROWSE_SPIKE_TAG = "browse_spike";

// HA wraps an action's result as {"response": ...}. With a response_template,
// "response" is what the template rendered: HA parses that as a Python literal
// when it can, so the knob may get an object, or the JSON text as a string
// (true/false/null aren't Python literals). Parse the string case into `doc`.
inline JsonVariantConst browse_spike_unwrap(JsonObjectConst message, JsonDocument &doc) {
  JsonVariantConst response = message["response"];
  if (response.is<const char *>()) {
    DeserializationError err = deserializeJson(doc, response.as<const char *>());
    if (err) {
      ESP_LOGW(BROWSE_SPIKE_TAG, "Response is a string but not JSON (%s)", err.c_str());
      return response;
    }
    ESP_LOGI(BROWSE_SPIKE_TAG, "Response arrived as JSON text; parsed it");
    return doc.as<JsonVariantConst>();
  }
  return response;
}

inline std::string browse_spike_str(JsonVariantConst v) {
  if (v.isNull()) return "-";
  if (v.is<const char *>()) return v.as<const char *>();
  std::string out;
  serializeJson(v, out);
  return out;
}

inline void browse_spike_log_memory(const char *when) {
#ifdef USE_ESP32
  ESP_LOGI(BROWSE_SPIKE_TAG, "Memory %s: internal free %u (largest %u), PSRAM free %u (largest %u)", when,
           (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
           (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
           (unsigned) heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
           (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM));
#else
  ESP_LOGI(BROWSE_SPIKE_TAG, "Memory %s: (not measured on this platform)", when);
#endif
}

// Log one item per line, from the trimmed form the response templates make:
// {t: title, c: media class, ty: content type, id: content id, p: can play,
//  e: can expand, img: thumbnail}. Keeps the first thumbnail URL seen.
inline void browse_spike_log_items(JsonArrayConst items, int offset, std::string &first_thumbnail) {
  int i = offset;
  for (JsonObjectConst item : items) {
    ESP_LOGI(BROWSE_SPIKE_TAG, "  [%d] %s | class=%s type=%s play=%s expand=%s", i,
             browse_spike_str(item["t"]).c_str(), browse_spike_str(item["c"]).c_str(),
             browse_spike_str(item["ty"]).c_str(), browse_spike_str(item["p"]).c_str(),
             browse_spike_str(item["e"]).c_str());
    ESP_LOGI(BROWSE_SPIKE_TAG, "      id=%s", browse_spike_str(item["id"]).c_str());
    std::string img = browse_spike_str(item["img"]);
    if (img != "-") {
      ESP_LOGI(BROWSE_SPIKE_TAG, "      img=%s", img.c_str());
      if (first_thumbnail.empty()) first_thumbnail = img;
    }
    i++;
  }
}

// A response template that trims one browse_media level to a page of items, in
// the short form browse_spike_log_items reads. Empty when not paged, which
// sends no template: HA returns the whole level as it is.
inline std::string browse_spike_page_template(const std::string &entity, bool paged, float offset, float limit) {
  if (!paged) return "";
  std::string o = std::to_string((int) offset), n = std::to_string((int) limit);
  return "{%- set r = response['" + entity + "'] -%}"
         "{%- set kids = r.children or [] -%}"
         "{%- set ns = namespace(items=[]) -%}"
         "{%- for c in kids[" + o + ":" + o + "+" + n + "] -%}"
         "{%- set ns.items = ns.items + [{'t': c.title, 'c': c.media_class, 'ty': c.media_content_type,"
         " 'id': c.media_content_id, 'p': c.can_play, 'e': c.can_expand, 'img': c.thumbnail}] -%}"
         "{%- endfor -%}"
         "{{ {'title': r.title, 'class': r.media_class, 'total': kids | length, 'offset': " + o +
         ", 'items': ns.items} | to_json }}";
}

// get_library already pages (limit, offset); trim each item to the short form,
// and list the first item's keys, to see what MA sends (resume position?).
inline std::string browse_spike_library_template() {
  return "{%- set ns = namespace(items=[]) -%}"
         "{%- for i in response['items'] -%}"
         "{%- set ns.items = ns.items + [{'t': i.get('name'), 'c': i.get('media_type'), 'id': i.get('uri'),"
         " 'img': i.get('image'), 'a': (i.get('artists') or []) | map(attribute='name') | join(', ')}] -%}"
         "{%- endfor -%}"
         "{{ {'count': ns.items | length, 'keys': (response['items'][0].keys() | list)"
         " if response['items'] else [], 'items': ns.items} | to_json }}";
}

// Log a browse_media response. Raw: {"response": {entity: level}} with every
// child in full; paged: what browse_spike_page_template rendered.
inline std::string browse_spike_on_browse(JsonObjectConst message, bool paged, float offset,
                                          std::string &first_thumbnail) {
  size_t bytes = measureJson(message);
  first_thumbnail.clear();
  char buf[160];
  if (paged) {
    JsonDocument doc;
    JsonVariantConst page = browse_spike_unwrap(message, doc);
    ESP_LOGI(BROWSE_SPIKE_TAG, "Level '%s' (%s): %d items in all; this page:", browse_spike_str(page["title"]).c_str(),
             browse_spike_str(page["class"]).c_str(), page["total"].as<int>());
    browse_spike_log_items(page["items"].as<JsonArrayConst>(), (int) offset, first_thumbnail);
    snprintf(buf, sizeof(buf), "paged: '%s', %d of %d items, %u bytes", browse_spike_str(page["title"]).c_str(),
             (int) page["items"].size(), page["total"].as<int>(), (unsigned) bytes);
    return buf;
  }
  // One entry per entity; there's just the one player.
  for (JsonPairConst entity : message["response"].as<JsonObjectConst>()) {
    JsonObjectConst level = entity.value().as<JsonObjectConst>();
    JsonArrayConst children = level["children"].as<JsonArrayConst>();
    ESP_LOGI(BROWSE_SPIKE_TAG, "%s: level '%s' (%s), %d children, %u bytes as JSON", entity.key().c_str(),
             browse_spike_str(level["title"]).c_str(), browse_spike_str(level["media_class"]).c_str(),
             (int) children.size(), (unsigned) bytes);
    // Log the page the offset and limit would pick, at most 10, in short form.
    JsonDocument shortform;
    JsonArray items = shortform.to<JsonArray>();
    int start = (int) offset;
    for (int i = start; i < (int) children.size() && i < start + 10; i++) {
      JsonObjectConst c = children[i];
      JsonObject item = items.add<JsonObject>();
      item["t"] = c["title"];
      item["c"] = c["media_class"];
      item["ty"] = c["media_content_type"];
      item["id"] = c["media_content_id"];
      item["p"] = c["can_play"];
      item["e"] = c["can_expand"];
      item["img"] = c["thumbnail"];
    }
    browse_spike_log_items(items, start, first_thumbnail);
    snprintf(buf, sizeof(buf), "raw: '%s', %d children, %u bytes", browse_spike_str(level["title"]).c_str(),
             (int) children.size(), (unsigned) bytes);
    return buf;
  }
  return "raw: empty response";
}

inline std::string browse_spike_on_library(JsonObjectConst message, float offset, std::string &first_thumbnail) {
  size_t bytes = measureJson(message);
  first_thumbnail.clear();
  JsonDocument doc;
  JsonVariantConst page = browse_spike_unwrap(message, doc);
  ESP_LOGI(BROWSE_SPIKE_TAG, "First item's keys: %s", browse_spike_str(page["keys"]).c_str());
  JsonArrayConst items = page["items"].as<JsonArrayConst>();
  int i = (int) offset;
  for (JsonObjectConst item : items) {
    ESP_LOGI(BROWSE_SPIKE_TAG, "  [%d] %s | %s | %s", i++, browse_spike_str(item["t"]).c_str(),
             browse_spike_str(item["a"]).c_str(), browse_spike_str(item["c"]).c_str());
    ESP_LOGI(BROWSE_SPIKE_TAG, "      id=%s", browse_spike_str(item["id"]).c_str());
    std::string img = browse_spike_str(item["img"]);
    if (img != "-") {
      ESP_LOGI(BROWSE_SPIKE_TAG, "      img=%s", img.c_str());
      if (first_thumbnail.empty()) first_thumbnail = img;
    }
  }
  char buf[120];
  snprintf(buf, sizeof(buf), "library: %d items from offset %d, %u bytes", (int) items.size(), (int) offset,
           (unsigned) bytes);
  return buf;
}

// Thumbnails can be paths on HA ("/api/..."); those go to HA's base URI.
inline std::string browse_spike_absolute_url(const std::string &url, const std::string &base) {
  if (url.rfind("http", 0) == 0) return url;
  return base + url;
}
