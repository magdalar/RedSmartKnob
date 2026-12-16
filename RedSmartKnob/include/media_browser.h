#pragma once

// The media browser's data (media_browser.yaml, issue #41): a stack of the
// levels opened so far, each with the items loaded so far, and the calls to
// Home Assistant that fill them, one page at a time.
//
// Where the items come from:
// - Music Assistant's root, and what an artist, album or playlist holds:
//   media_player.browse_media, cut to one page by a response template that HA
//   renders (a whole level can be over the 64 KB a response may have).
// - The library's folders (artists, albums, tracks, ...):
//   music_assistant.get_library, which pages with limit and offset.
//   browse_media lists only their first 500 items.
//
// One call is in flight at a time. Each has a sequence number that its
// response handler gets back (the script's parameter), so a reply that comes
// after its timeout, or for a level that has been left, is dropped. ESPHome
// 2026.11.1 never forgets the handler of a call that got no reply, and numbers
// calls per set of script parameter types, so every call goes through the one
// script, media_browser_call.

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "esphome/components/json/json_util.h"
#include "esphome/core/log.h"
#include "list_scroll.h"

namespace redsmartknob::media_browser {

static const char* const TAG = "media_browser";

// Items per call: a page is about 8 KB as JSON.
static constexpr int PAGE_SIZE = 30;

enum class Source : uint8_t { BROWSE, LIBRARY };

struct Item {
  std::string title;
  std::string subtitle;  // artists, for library items
  std::string id;        // content id or MA URI
  std::string type;      // content type or MA media type
  std::string thumbnail;
  std::string letter;  // what it sorts under (letter_of)
  bool can_play = false;
  bool can_expand = false;
};

struct Level {
  uint32_t serial = 0;  // tells levels apart, also after one is left
  Source source = Source::BROWSE;
  std::string id;  // empty: MA's root
  std::string type;
  std::string title;
  // The artist of what it lists, if one: the artist opened, or the album's.
  std::string artist;
  std::vector<Item> items;
  bool complete = false;  // every item is loaded
  size_t selected = 0;    // the UI's selected item, kept when going back
};

// A page to load: which level, from where.
struct Request {
  uint32_t seq = 0;
  uint32_t level = 0;  // Level::serial
  Source source = Source::BROWSE;
  std::string id;
  std::string type;
  int offset = 0;
};

// The library folders at MA's root, by content id, and the media type
// get_library lists them by. Podcasts are left out: MA lists none here, and
// browse_media can't open their episodes (#41). So are audiobooks for now:
// one Audiobookshelf per user is registered, and progress and series need
// more than these actions give (#65).
struct Folder {
  const char* id;
  const char* media_type;
};
static constexpr Folder FOLDERS[] = {
    {"artists", "artist"},     {"albums", "album"}, {"tracks", "track"},
    {"playlists", "playlist"}, {"radio", "radio"},
};

inline const Folder* find_folder(const std::string& id) {
  for (const Folder& folder : FOLDERS) {
    if (id == folder.id) return &folder;
  }
  return nullptr;
}

inline std::string json_string(JsonVariantConst value) {
  return value.is<const char*>() ? value.as<const char*>() : "";
}

// A response template that cuts one browse_media level to a page of items in
// short form: {t: title, id, ty: content type, p: can play, e: can expand,
// img: thumbnail}, with the level's title and item count.
inline std::string browse_template(const std::string& entity, int offset) {
  const std::string from = std::to_string(offset);
  const std::string to = std::to_string(offset + PAGE_SIZE);
  return "{%- set r = response['" + entity +
         "'] -%}"
         "{%- set kids = r.children or [] -%}"
         "{%- set ns = namespace(items=[]) -%}"
         "{%- for c in kids[" +
         from + ":" + to +
         "] -%}"
         "{%- set ns.items = ns.items + [{'t': c.title, 'id': "
         "c.media_content_id, 'ty': c.media_content_type, 'p': c.can_play, "
         "'e': c.can_expand, 'img': c.thumbnail}] -%}"
         "{%- endfor -%}"
         "{{ {'title': r.title, 'total': kids | length, 'items': ns.items} | "
         "to_json }}";
}

// get_library already pages; cut each item to short form: {t: name, id: URI,
// ty: media type, a: artists, img: image}.
inline std::string library_template() {
  return "{%- set ns = namespace(items=[]) -%}"
         "{%- for i in response['items'] -%}"
         "{%- set ns.items = ns.items + [{'t': i.get('name'), 'id': "
         "i.get('uri'), 'ty': i.get('media_type'), 'a': (i.get('artists') or "
         "[]) | map(attribute='name') | join(', '), 'img': i.get('image')}] -%}"
         "{%- endfor -%}"
         "{{ {'items': ns.items} | to_json }}";
}

// The letter a title sorts under, near enough to Music Assistant's sort
// names: a leading article dropped ("The Beatles" under B), letters upper
// case, digits and signs under "#". Other scripts give their first
// character, whole (UTF-8).
inline std::string letter_of(const std::string& title) {
  static const char* const ARTICLES[] = {"the ", "a ",   "an ",  "de ",
                                         "la ",  "le ",  "les ", "el ",
                                         "los ", "las ", "dj "};
  size_t start = 0;
  while (start < title.size() && title[start] == ' ') start++;
  for (const char* article : ARTICLES) {
    const size_t n = strlen(article);
    if (title.size() <= start + n) continue;
    bool match = true;
    for (size_t i = 0; i < n && match; i++)
      match = tolower((unsigned char)title[start + i]) == article[i];
    if (match) {
      start += n;
      break;
    }
  }
  if (start >= title.size()) return "#";
  const unsigned char c = title[start];
  if (c < 0x80) {
    if (isalpha(c)) return std::string(1, (char)toupper(c));
    return "#";
  }
  size_t end = start + 1;
  while (end < title.size() && ((unsigned char)title[end] & 0xC0) == 0x80)
    end++;
  return title.substr(start, end - start);
}

// What can be opened among library items: the rest only play.
inline bool library_type_expands(const std::string& media_type) {
  return media_type == "artist" || media_type == "album" ||
         media_type == "playlist";
}

class Browser {
 public:
  // Start over at MA's root.
  void open_root() {
    this->levels_.clear();
    this->push_(Source::BROWSE, "", "", "Library");
  }

  // Open the item at `index` on the current level, if it opens.
  bool open(size_t index) {
    const Item* item = this->item(index);
    if (item == nullptr || !item->can_expand) return false;
    const Folder* folder =
        this->levels_.size() == 1 ? find_folder(item->id) : nullptr;
    if (folder != nullptr) {
      this->push_(Source::LIBRARY, folder->media_type, "", item->title);
    } else {
      const std::string artist =
          item->type == "artist" ? item->title : item->subtitle;
      this->push_(Source::BROWSE, item->id, item->type, item->title);
      this->levels_.back().artist = artist;
    }
    return true;
  }

  // Go back a level. False at the root (or with nothing open).
  bool back() {
    if (this->levels_.size() <= 1) return false;
    this->levels_.pop_back();
    this->error_.clear();
    return true;
  }

  // Ask for the current level's next page, unless it is all loaded or a page
  // is already on its way.
  bool more() {
    Level* level = this->top_();
    if (level == nullptr || level->complete || this->loading()) return false;
    this->want_(*level);
    return true;
  }

  // The call to make now, if one is wanted and none is in flight; it is then
  // in flight until on_response, on_error or on_timeout with its seq.
  const Request* start_next() {
    if (this->in_flight_.seq != 0 || this->wanted_.seq == 0) return nullptr;
    const Level* level = this->top_();
    if (level == nullptr || level->serial != this->wanted_.level) {
      this->wanted_ = {};  // for a level that has been left
      return nullptr;
    }
    this->in_flight_ = this->wanted_;
    this->wanted_ = {};
    ESP_LOGD(TAG, "Call %u: %s '%s' from %d", (unsigned)this->in_flight_.seq,
             this->in_flight_.source == Source::LIBRARY ? "library" : "browse",
             this->in_flight_.id.c_str(), this->in_flight_.offset);
    return &this->in_flight_;
  }

  // The call in flight; valid while one is (seq != 0).
  const Request& in_flight() const { return this->in_flight_; }

  // A call's reply, as on_success gets it: {"response": what the template
  // rendered}. HA sends that as an object, or as JSON text when it holds
  // true/false/null (it parses only Python literals). False when `seq` wasn't
  // the call in flight: a late reply, which changes nothing.
  bool on_response(uint32_t seq, JsonObjectConst message) {
    if (!this->finish_(seq)) return false;
    Level* level = this->level_for_reply_();
    if (level == nullptr) return true;
    JsonDocument doc;
    JsonVariantConst page = message["response"];
    if (page.is<const char*>()) {
      DeserializationError err = deserializeJson(doc, page.as<const char*>());
      if (err) {
        this->fail_(*level, std::string("Bad reply: ") + err.c_str());
        return true;
      }
      page = doc.as<JsonVariantConst>();
    }
    JsonArrayConst items = page["items"].as<JsonArrayConst>();
    for (JsonObjectConst entry : items) {
      Item item;
      item.title = json_string(entry["t"]);
      item.id = json_string(entry["id"]);
      item.type = json_string(entry["ty"]);
      item.thumbnail = json_string(entry["img"]);
      if (level->source == Source::LIBRARY) {
        item.subtitle = json_string(entry["a"]);
        item.can_play = true;
        item.can_expand = library_type_expands(item.type);
      } else {
        item.can_play = entry["p"].as<bool>();
        item.can_expand = entry["e"].as<bool>();
        // An artist's albums, an album's tracks: by that artist. MA titles
        // tracks "Artist - Track"; the artist goes on its own line instead.
        item.subtitle = level->artist;
        const std::string prefix = level->artist + " - ";
        if (!level->artist.empty() && item.title.size() > prefix.size() &&
            item.title.compare(0, prefix.size(), prefix) == 0) {
          item.title.erase(0, prefix.size());
        }
      }
      item.letter = letter_of(item.title);
      // At MA's root, only the library folders: the rest are HA's media
      // sources, whose thumbnails need HA's auth.
      if (level->id.empty() && level->source == Source::BROWSE &&
          find_folder(item.id) == nullptr) {
        continue;
      }
      level->items.push_back(std::move(item));
    }
    if (level->source == Source::BROWSE) {
      if (level->title.empty()) level->title = json_string(page["title"]);
      // The root is one page: it is filtered, so its count isn't the total.
      level->complete =
          level->id.empty() ||
          this->done_.offset + (int)items.size() >= page["total"].as<int>();
    } else {
      level->complete = (int)items.size() < PAGE_SIZE;
    }
    ESP_LOGD(TAG, "Call %u: %d items, %d in '%s'%s", (unsigned)seq,
             (int)items.size(), (int)level->items.size(), level->title.c_str(),
             level->complete ? ", all" : "");
    return true;
  }

  // As on_response, for a call that failed.
  bool on_error(uint32_t seq, const std::string& error) {
    if (!this->finish_(seq)) return false;
    Level* level = this->level_for_reply_();
    if (level != nullptr) this->fail_(*level, error);
    return true;
  }

  // As on_response, for a call that got no reply in time.
  bool on_timeout(uint32_t seq) {
    if (seq == 0 || seq != this->in_flight_.seq) return false;
    ESP_LOGW(TAG, "Call %u: no reply", (unsigned)seq);
    return this->on_error(seq, "No reply from Home Assistant");
  }

  // The current level, or null before open_root.
  const Level* top() const {
    return this->levels_.empty() ? nullptr : &this->levels_.back();
  }
  size_t depth() const { return this->levels_.size(); }

  const Item* item(size_t index) const {
    const Level* level = this->top();
    return level != nullptr && index < level->items.size()
               ? &level->items[index]
               : nullptr;
  }

  // Select the current level's item at `index`, kept within its items.
  // Returns the selected index.
  size_t select(int index) {
    Level* level = this->top_();
    if (level == nullptr) return 0;
    const int last = (int)level->items.size() - 1;
    level->selected = (size_t)std::max(0, std::min(index, last));
    return level->selected;
  }

  size_t selected() const {
    const Level* level = this->top();
    return level == nullptr ? 0 : level->selected;
  }

  // Where a letter step from `from` lands among the loaded items: forward,
  // the first item of the next letter; back, the first of this letter, or of
  // the one before if `from` is already there. `from` itself when there is
  // no such item (yet).
  size_t letter_step(size_t from, int direction) const {
    const Level* level = this->top();
    if (level == nullptr || from >= level->items.size()) return from;
    const std::vector<Item>& items = level->items;
    size_t i = from;
    if (direction > 0) {
      while (i < items.size() && items[i].letter == items[from].letter) i++;
      return i < items.size() ? i : from;
    }
    // The start of this letter's run...
    while (i > 0 && items[i - 1].letter == items[from].letter) i--;
    if (i < from) return i;
    // ...or of the one before.
    if (i == 0) return from;
    i--;
    while (i > 0 && items[i - 1].letter == items[i].letter) i--;
    return i;
  }

  // A page of the current level is wanted or on its way.
  bool loading() const {
    const Level* level = this->top();
    if (level == nullptr) return false;
    return (this->wanted_.seq != 0 && this->wanted_.level == level->serial) ||
           (this->in_flight_.seq != 0 &&
            this->in_flight_.level == level->serial);
  }

  // Why the current level's last page didn't load; empty if it did.
  const std::string& error() const { return this->error_; }

  // For the tests (dev_tools.yaml): the levels' titles, and the current level
  // with up to 8 of its items from `start` (an API response is cut at about 5
  // KB).
  void to_json(JsonObject root, size_t start) const {
    JsonArray path = root["path"].to<JsonArray>();
    for (const Level& level : this->levels_) path.add(level.title);
    root["loading"] = this->loading();
    root["error"] = this->error_;
    const Level* level = this->top();
    if (level == nullptr) return;
    root["source"] = level->source == Source::LIBRARY ? "library" : "browse";
    root["complete"] = level->complete;
    root["count"] = level->items.size();
    root["selected"] = level->selected;
    JsonArray items = root["items"].to<JsonArray>();
    for (size_t i = start; i < level->items.size() && i < start + 8; i++) {
      const Item& item = level->items[i];
      JsonObject entry = items.add<JsonObject>();
      entry["title"] = item.title;
      entry["subtitle"] = item.subtitle;
      entry["id"] = item.id;
      entry["type"] = item.type;
      entry["thumbnail"] = item.thumbnail;
      entry["can_play"] = item.can_play;
      entry["can_expand"] = item.can_expand;
    }
  }

 protected:
  Level* top_() {
    return this->levels_.empty() ? nullptr : &this->levels_.back();
  }

  void push_(Source source, const std::string& id, const std::string& type,
             const std::string& title) {
    Level level;
    level.serial = ++this->next_serial_;
    level.source = source;
    level.id = id;
    level.type = type;
    level.title = title;
    this->levels_.push_back(std::move(level));
    this->error_.clear();
    this->want_(this->levels_.back());
  }

  void want_(const Level& level) {
    this->wanted_ = {};
    this->wanted_.seq = ++this->next_seq_;
    this->wanted_.level = level.serial;
    this->wanted_.source = level.source;
    this->wanted_.id = level.id;
    this->wanted_.type = level.type;
    this->wanted_.offset = (int)level.items.size();
    this->error_.clear();
  }

  // Ends the call `seq`, if it is the one in flight.
  bool finish_(uint32_t seq) {
    if (seq == 0 || seq != this->in_flight_.seq) {
      ESP_LOGD(TAG, "Call %u: late reply, dropped", (unsigned)seq);
      return false;
    }
    this->done_ = this->in_flight_;
    this->in_flight_ = {};
    return true;
  }

  // The level the call just finished was for, or null if it has been left.
  Level* level_for_reply_() {
    Level* level = this->top_();
    if (level == nullptr || level->serial != this->done_.level ||
        (int)level->items.size() != this->done_.offset) {
      ESP_LOGD(TAG, "Call %u: level left, reply dropped",
               (unsigned)this->done_.seq);
      return nullptr;
    }
    return level;
  }

  void fail_(Level& level, const std::string& error) {
    ESP_LOGW(TAG, "Loading '%s' failed: %s", level.title.c_str(),
             error.c_str());
    this->error_ = error;
  }

  std::vector<Level> levels_;
  Request wanted_;
  Request in_flight_;
  Request done_;  // the call whose reply is being handled
  uint32_t next_seq_ = 0;
  uint32_t next_serial_ = 0;
  std::string error_;
};

inline Browser& browser() {
  static Browser instance;
  return instance;
}

// The Library page's drags and flicks (lvgl_page_media_browser.yaml).
inline list_scroll::Scroller& scroller() {
  static list_scroll::Scroller instance;
  return instance;
}

}  // namespace redsmartknob::media_browser
