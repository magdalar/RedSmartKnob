#pragma once

// The media browser's data (media_browser.yaml, issue #41): a stack of the
// levels opened so far, each with a window of its items loaded so far, and
// the calls to Home Assistant that fill them, one page at a time.
//
// Where the items come from:
// - Music Assistant's root, and what an artist, album or playlist holds:
//   media_player.browse_media, cut to one page by a response template that HA
//   renders (a whole level can be over the 64 KB a response may have).
// - The library's folders (artists, albums, tracks, ...):
//   music_assistant.get_library, which pages with limit and offset.
//   browse_media lists only their first 500 items. A library folder also gets
//   a letter index (where each first letter starts, issue #66), so a fast
//   flick can jump to a letter that isn't loaded: the window then starts
//   over there, and grows from it both ways.
// - The letter index: from Music Assistant's own letter_index, through
//   mass_queue.send_command (MA Queue Actions), for artists, albums and
//   tracks when its config entry is set (issue #79); else, or if that fails,
//   built from get_library's names, a chunk at a time.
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
// Items per letter index call. HA gets them all from MA (a few hundred KB
// for tracks) and sends the knob only where each letter starts.
static constexpr int INDEX_CHUNK = 1000;
// Rows shown above the selected one: after a jump, the page before is
// loaded too, to fill them.
static constexpr int ROWS_ABOVE = 2;
// The UI loads the next page when the selection gets this close to an edge
// of the window (half a page, so a flick seldom reaches it).
static constexpr int PREFETCH = 15;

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

// Where a letter's items start in a library folder.
struct Letter {
  std::string letter;
  int start = 0;
};

struct Level {
  uint32_t serial = 0;  // tells levels apart, also after one is left
  Source source = Source::BROWSE;
  std::string id;  // empty: MA's root
  std::string type;
  std::string title;
  // The artist of what it lists, if one: the artist opened, or the album's.
  std::string artist;
  // The loaded window: items[i] is the level's item base + i.
  std::vector<Item> items;
  int base = 0;
  bool complete = false;  // the window reaches the last item
  size_t selected = 0;    // the UI's selected item, kept when going back
  // The letter index (library folders): letters in order, built a chunk at
  // a time; total is the item count once it is all in, else -1.
  std::vector<Letter> letters;
  std::vector<Letter> letters_found;  // as the chunks had them
  // The next chunk to ask for; -1: none asked for yet, -2: no more.
  int index_offset = -1;
  int total = -1;

  int end() const { return this->base + (int)this->items.size(); }
};

// A call to make: which level, what for, from where.
struct Request {
  enum Kind : uint8_t { PAGE, INDEX };
  uint32_t seq = 0;
  uint32_t level = 0;  // Level::serial
  Kind kind = PAGE;
  Source source = Source::BROWSE;
  std::string id;
  std::string type;
  int offset = 0;
  int limit = PAGE_SIZE;
  bool before = false;   // a page that goes before the window
  bool from_ma = false;  // the letter index from MA's letter_index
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

// MA's letter_index command for a library media type, or empty if MA has
// none for it (it has them for artists, albums and tracks).
inline std::string ma_index_command(const std::string& media_type) {
  if (media_type == "artist" || media_type == "album" || media_type == "track")
    return "music/" + media_type + "s/letter_index";
  return "";
}

// The arguments of MA's letter_index, as a data template that HA renders to
// a dict: the Library's sort, and the MA user (#77) if one is set.
inline std::string ma_index_data(const std::string& username) {
  std::string data = "{{ {'sort_field': 'sort_name'";
  if (!username.empty()) {
    data += ", 'user': '";
    for (char c : username) {
      if (c == '\\' || c == '\'') data += '\\';
      data += c;
    }
    data += "'";
  }
  return data + "} }}";
}

// mass_queue.send_command answers {"result": [{letter, offset}, ...]};
// cut to {m: [[letter, offset], ...]}.
inline std::string ma_index_template() {
  return "{%- set ns = namespace(out=[]) -%}"
         "{%- for e in response['result'] -%}"
         "{%- set ns.out = ns.out + [[e['letter'], e['offset']]] -%}"
         "{%- endfor -%}"
         "{{ {'m': ns.out} | to_json }}";
}

// Sort names as Music Assistant makes them (create_sort_name): lower case,
// accents dropped, leading punctuation dropped, then one leading article.
static const char* const SORT_PUNCTUATION = ",.:!?([{<>)]}/`'\"";
static const char* const SORT_ARTICLES[] = {"the ", "de ",  "les ", "dj ",
                                            "las ", "los ", "le ",  "la ",
                                            "el ",  "a ",   "an "};

// A letter index chunk: where each letter starts among this chunk's items,
// as [[letter, index], ...], and how many items it had: {l: [...], n: count}.
// `last` is the letter the chunk before ended on.
//
// MA sorts by sort names, which for most artists and albums drop a leading
// article ("The Beatles" under B), but for tracks, and some artists, don't
// ("A Day in the Life" under A). So each item has up to three candidate
// letters, of its name as it is, without leading punctuation, and without
// that and an article; in MA's order the letters only go forward, so the
// item gets the first candidate not before the letter so far (or, if all are
// before it, the last: one out of place, which clean_letters drops). Letters
// go "#", A to Z, then the rest.
inline std::string library_index_template(const std::string& last = "") {
  std::string articles;
  for (const char* article : SORT_ARTICLES)
    articles += std::string(articles.empty() ? "" : ", ") + "'" + article + "'";
  // As Jinja string literals in double quotes.
  auto quoted = [](const std::string& text) {
    std::string out = "\"";
    for (char c : text) {
      if (c == '"' || c == '\\') out += '\\';
      out += c;
    }
    return out + "\"";
  };
  return "{%- set az = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' -%}"
         // Accented letters (Latin-1) folded to their base letter.
         "{%- set fold = {'A': 'ÀÁÂÃÄÅÆ', 'C': 'Ç', 'E': 'ÈÉÊË', 'I': 'ÌÍÎÏ', "
         "'N': 'Ñ', 'O': 'ÒÓÔÕÖØ', 'U': 'ÙÚÛÜ', 'Y': 'Ý'} -%}"
         "{%- set ns = namespace(last=" +
         quoted(last) +
         ", out=[]) -%}"
         "{%- set ns.lastr = -1 if not ns.last else (0 if ns.last == '#' else "
         "(az.find(ns.last) + 1 if ns.last in az else 27)) -%}"
         "{%- for i in response['items'] -%}"
         "{%- set n = (i.get('name') or '') | lower | trim -%}"
         "{%- set ns.p = n -%}"
         "{%- for _ in range(n | length) if ns.p[:1] and ns.p[:1] in " +
         quoted(SORT_PUNCTUATION) +
         " -%}{%- set ns.p = ns.p[1:] -%}{%- endfor -%}"
         "{%- set ns.s = ns.p -%}{%- set ns.done = false -%}"
         "{%- for a in [" +
         articles +
         "] if not ns.done and ns.s.startswith(a) -%}"
         "{%- set ns.s = ns.s[a | length:] | trim -%}{%- set ns.done = true -%}"
         "{%- endfor -%}"
         "{%- set ns.best = '' -%}{%- set ns.bestr = -1 -%}"
         "{%- set ns.max = '#' -%}{%- set ns.maxr = -1 -%}"
         "{%- for t in [n, ns.p, ns.s] -%}"
         "{%- set ns.c = t.strip()[:1] | upper -%}"
         "{%- for base, accented in fold.items() if ns.c and ns.c in accented "
         "-%}{%- set ns.c = base -%}{%- endfor -%}"
         "{%- if not (ns.c and ns.c.isalpha()) -%}{%- set ns.c = '#' -%}"
         "{%- endif -%}"
         "{%- set ns.r = 0 if ns.c == '#' else (az.find(ns.c) + 1 if ns.c in "
         "az "
         "else 27) -%}"
         "{%- if ns.r >= ns.lastr and (ns.bestr < 0 or ns.r < ns.bestr) -%}"
         "{%- set ns.best = ns.c -%}{%- set ns.bestr = ns.r -%}{%- endif -%}"
         "{%- if ns.r > ns.maxr -%}{%- set ns.max = ns.c -%}"
         "{%- set ns.maxr = ns.r -%}{%- endif -%}"
         "{%- endfor -%}"
         "{%- set c = ns.best if ns.bestr >= 0 else ns.max -%}"
         "{%- if c != ns.last -%}"
         "{%- set ns.out = ns.out + [[c, loop.index0]] -%}"
         "{%- set ns.last = c -%}"
         "{%- set ns.lastr = ns.bestr if ns.bestr >= 0 else ns.maxr -%}"
         "{%- endif -%}"
         "{%- endfor -%}"
         "{{ {'l': ns.out, 'n': response['items'] | length} | to_json }}";
}

// The letter a title sorts under, as Music Assistant sorts it (its sort
// names, above): "The Beatles" under B, "Émilie" under E, digits and signs
// under "#". Letters of other scripts give themselves, whole (UTF-8).
inline std::string letter_of(const std::string& title) {
  size_t start = 0;
  while (start < title.size() &&
         (title[start] == ' ' || strchr(SORT_PUNCTUATION, title[start])))
    start++;
  for (const char* article : SORT_ARTICLES) {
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
  while (start < title.size() && title[start] == ' ') start++;
  if (start >= title.size()) return "#";
  const unsigned char c = title[start];
  if (c < 0x80) {
    if (isalpha(c)) return std::string(1, (char)toupper(c));
    return "#";
  }
  size_t end = start + 1;
  while (end < title.size() && ((unsigned char)title[end] & 0xC0) == 0x80)
    end++;
  // Latin-1 letters (UTF-8 C3 xx): accents dropped.
  if (c == 0xC3 && end == start + 2) {
    static const char FOLD[] =
        "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYTsAAAAAAACEEEEIIII"
        "DNOOOOOxOUUUUYTY";
    const unsigned char low = (unsigned char)title[start + 1];
    if (low >= 0x80 && low <= 0xBF) {
      const char folded = FOLD[low - 0x80];
      if (folded != 'x' && folded != 's' && folded != 'T' && folded != 'D')
        return std::string(1, folded);
    }
  }
  return title.substr(start, end - start);
}

// Where letters sort: "#", then A to Z, then the rest (other scripts), as MA
// sorts its sort names.
inline bool letter_before(const std::string& a, const std::string& b) {
  auto rank = [](const std::string& letter) {
    if (letter == "#") return 0;
    if (letter.size() == 1 && letter[0] >= 'A' && letter[0] <= 'Z')
      return 1 + letter[0] - 'A';
    return 27;
  };
  const int ra = rank(a), rb = rank(b);
  return ra != rb ? ra < rb : (ra == 27 && a < b);
}

// The letter index from the letters as found, in MA's order, over its
// first `end` items. MA sorts by each item's own sort name, which a few
// items get from elsewhere: "DJ Shadow" among the D's though its letter is
// S, "The Chemical Brothers" among the T's, a Greek name among the B's. Such
// a run inside another letter's is dropped; then the letters kept are those
// that go forward through the alphabet covering the most items. So a jump
// lands where a letter's items are, and the letters go A, B, C.
inline std::vector<Letter> clean_letters(const std::vector<Letter>& found,
                                         int end) {
  std::vector<Letter> runs;
  for (const Letter& entry : found) {
    if (!runs.empty() && runs.back().letter == entry.letter) continue;
    // X, Y, X: Y interrupts X's run.
    if (runs.size() >= 2 && runs[runs.size() - 2].letter == entry.letter) {
      runs.pop_back();
      continue;
    }
    runs.push_back(entry);
  }
  // The heaviest run of letters in alphabet order (weighted by items).
  const size_t n = runs.size();
  std::vector<int> best(n), prev(n, -1);
  int top = -1;
  for (size_t i = 0; i < n; i++) {
    const int next = i + 1 < n ? runs[i + 1].start : end;
    const int size = std::max(1, next - runs[i].start);
    best[i] = size;
    for (size_t j = 0; j < i; j++) {
      if (letter_before(runs[j].letter, runs[i].letter) &&
          best[j] + size > best[i]) {
        best[i] = best[j] + size;
        prev[i] = (int)j;
      }
    }
    if (top < 0 || best[i] > best[top]) top = (int)i;
  }
  std::vector<Letter> letters;
  for (int i = top; i >= 0; i = prev[i]) letters.push_back(runs[i]);
  std::reverse(letters.begin(), letters.end());
  return letters;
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
    this->ma_index_failed_ = false;  // try MA's letter index again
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
    this->wanted_index_ = {};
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

  // Ask for the page the selection is coming to, within `margin` items of
  // an edge of the window: the one before it, or the next. False if neither
  // is needed, or a page is already on its way.
  bool fill(int margin = PREFETCH) {
    Level* level = this->top_();
    if (level == nullptr || this->loading()) return false;
    const int selected = (int)level->selected;
    if (level->base > 0 && selected - level->base < margin) {
      this->want_before_(*level);
      return true;
    }
    if (!level->complete && level->end() - selected <= margin) {
      this->want_(*level);
      return true;
    }
    return false;
  }

  // Whether to ask MA for the letter index (mass_queue's config entry is
  // set). A change also forgets that it failed.
  void set_ma_index(bool on) {
    if (on != this->ma_index_) this->ma_index_failed_ = false;
    this->ma_index_ = on;
  }

  // The call to make now, if one is wanted and none is in flight; it is then
  // in flight until on_response, on_error or on_timeout with its seq. Pages
  // go before the letter index.
  const Request* start_next() {
    if (this->in_flight_.seq != 0) return nullptr;
    const Level* level = this->top_();
    for (Request* wanted : {&this->wanted_, &this->wanted_index_}) {
      if (wanted->seq == 0) continue;
      if (level == nullptr || level->serial != wanted->level) {
        *wanted = {};  // for a level that has been left
        continue;
      }
      this->in_flight_ = *wanted;
      *wanted = {};
      if (this->in_flight_.kind == Request::INDEX &&
          this->in_flight_.offset == 0) {
        this->in_flight_.from_ma =
            this->ma_index_ && !this->ma_index_failed_ &&
            !ma_index_command(this->in_flight_.id).empty();
        ESP_LOGI(TAG, "Letter index for '%s' from %s",
                 this->in_flight_.id.c_str(),
                 this->in_flight_.from_ma ? "Music Assistant's letter_index"
                                          : "get_library's names");
      }
      ESP_LOGD(TAG, "Call %u: %s '%s' from %d", (unsigned)this->in_flight_.seq,
               this->in_flight_.kind == Request::INDEX      ? "letter index"
               : this->in_flight_.source == Source::LIBRARY ? "library"
                                                            : "browse",
               this->in_flight_.id.c_str(), this->in_flight_.offset);
      return &this->in_flight_;
    }
    return nullptr;
  }

  // The call in flight; valid while one is (seq != 0).
  const Request& in_flight() const { return this->in_flight_; }

  // The response template for the letter index chunk in flight.
  std::string index_template() const {
    const Level* level = this->top();
    return library_index_template(level == nullptr ||
                                          level->letters_found.empty()
                                      ? ""
                                      : level->letters_found.back().letter);
  }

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
        if (this->done_.kind == Request::INDEX && this->done_.from_ma)
          this->fall_back_index_(*level, err.c_str());
        else if (this->done_.kind == Request::INDEX)
          ESP_LOGW(TAG, "Letter index: bad reply: %s", err.c_str());
        else
          this->fail_(*level, std::string("Bad reply: ") + err.c_str());
        return true;
      }
      page = doc.as<JsonVariantConst>();
    }
    if (this->done_.kind == Request::INDEX) {
      if (this->done_.from_ma)
        this->add_ma_index_(*level, page);
      else
        this->add_index_(*level, page);
      return true;
    }
    std::vector<Item> loaded;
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
      loaded.push_back(std::move(item));
    }
    if (this->done_.before) {
      level->items.insert(level->items.begin(),
                          std::make_move_iterator(loaded.begin()),
                          std::make_move_iterator(loaded.end()));
      level->base = this->done_.offset;
    } else {
      for (Item& item : loaded) level->items.push_back(std::move(item));
      if (level->source == Source::BROWSE) {
        if (level->title.empty()) level->title = json_string(page["title"]);
        // The root is one page: it is filtered, so its count isn't the total.
        level->complete =
            level->id.empty() ||
            this->done_.offset + (int)items.size() >= page["total"].as<int>();
      } else {
        level->complete = (int)items.size() < this->done_.limit ||
                          (level->total >= 0 && level->end() >= level->total);
      }
    }
    ESP_LOGD(TAG, "Call %u: %d items, %d-%d in '%s'%s", (unsigned)seq,
             (int)items.size(), level->base, level->end(), level->title.c_str(),
             level->complete ? ", all" : "");
    if (level->source == Source::LIBRARY && level->index_offset == -1 &&
        !level->complete && level->base == 0) {
      // More than a page: worth a letter index.
      level->index_offset = 0;
      this->want_index_(*level);
    }
    // After a jump, fill the rows above the selection.
    if (level->base > 0 && (int)level->selected - level->base < ROWS_ABOVE)
      this->want_before_(*level);
    return true;
  }

  // As on_response, for a call that failed.
  bool on_error(uint32_t seq, const std::string& error) {
    if (!this->finish_(seq)) return false;
    Level* level = this->level_for_reply_();
    if (level == nullptr) return true;
    if (this->done_.kind == Request::INDEX && this->done_.from_ma) {
      this->fall_back_index_(*level, error);
    } else if (this->done_.kind == Request::INDEX) {
      // Letter jumps keep to the loaded items.
      ESP_LOGW(TAG, "Letter index failed: %s", error.c_str());
      level->index_offset = -2;
    } else {
      this->fail_(*level, error);
    }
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

  // The current level's item at `index`, if it is loaded.
  const Item* item(size_t index) const {
    const Level* level = this->top();
    if (level == nullptr || (int)index < level->base ||
        (int)index >= level->end())
      return nullptr;
    return &level->items[index - level->base];
  }

  // Select the current level's item at `index`, kept within the loaded
  // items. Returns the selected index.
  size_t select(int index) {
    Level* level = this->top_();
    if (level == nullptr) return 0;
    if (level->items.empty()) return level->selected;
    level->selected =
        (size_t)std::max(level->base, std::min(index, level->end() - 1));
    return level->selected;
  }

  // Select the item at `index`, loaded or not: one that isn't starts the
  // window over there. True if it did (a page is then wanted).
  bool go_to(size_t index) {
    Level* level = this->top_();
    if (level == nullptr) return false;
    if (this->item(index) != nullptr) {
      level->selected = index;
      return false;
    }
    if (level->total >= 0 && (int)index >= level->total) return false;
    level->items.clear();
    level->base = (int)index;
    level->complete = false;
    level->selected = index;
    this->want_(*level);
    return true;
  }

  size_t selected() const {
    const Level* level = this->top();
    return level == nullptr ? 0 : level->selected;
  }

  // Where a letter step from `from` lands: forward, the first item of the
  // next letter; back, the first of this letter, or of the one before if
  // `from` is already there. `from` itself when there is no such item. With
  // a letter index this may be an item that isn't loaded (go_to it); without
  // one, only loaded items count.
  size_t letter_step(size_t from, int direction) const {
    const Level* level = this->top();
    if (level == nullptr) return from;
    if (!level->letters.empty()) {
      const std::vector<Letter>& letters = level->letters;
      // Before the first letter (items the index left out): on to it.
      if ((int)from < letters[0].start)
        return direction > 0 ? (size_t)letters[0].start : from;
      size_t at = 0;  // the letter `from` is under
      while (at + 1 < letters.size() && letters[at + 1].start <= (int)from)
        at++;
      if (direction > 0)
        return at + 1 < letters.size() ? (size_t)letters[at + 1].start : from;
      if ((int)from > letters[at].start) return letters[at].start;
      return at > 0 ? (size_t)letters[at - 1].start : from;
    }
    const Item* here = this->item(from);
    if (here == nullptr) return from;
    size_t i = from;
    if (direction > 0) {
      while (this->item(i) != nullptr && this->item(i)->letter == here->letter)
        i++;
      return this->item(i) != nullptr ? i : from;
    }
    // The start of this letter's run...
    while (i > 0 && this->item(i - 1) != nullptr &&
           this->item(i - 1)->letter == here->letter)
      i--;
    if (i < from) return i;
    // ...or of the one before.
    if (i == 0 || this->item(i - 1) == nullptr) return from;
    i--;
    while (i > 0 && this->item(i - 1) != nullptr &&
           this->item(i - 1)->letter == this->item(i)->letter)
      i--;
    return i;
  }

  // The letter the item at `index` sorts under: the letter index's, else
  // the loaded item's; empty if neither knows.
  std::string letter_at(size_t index) const {
    const Level* level = this->top();
    if (level == nullptr) return "";
    if (!level->letters.empty()) {
      std::string letter;
      for (const Letter& entry : level->letters) {
        if (entry.start > (int)index) break;
        letter = entry.letter;
      }
      return letter;
    }
    const Item* item = this->item(index);
    return item != nullptr ? item->letter : "";
  }

  // A page of the current level is wanted or on its way (not the letter
  // index, which loads unseen).
  bool loading() const {
    const Level* level = this->top();
    if (level == nullptr) return false;
    return (this->wanted_.seq != 0 && this->wanted_.level == level->serial) ||
           (this->in_flight_.seq != 0 &&
            this->in_flight_.kind == Request::PAGE &&
            this->in_flight_.level == level->serial);
  }

  // Why the current level's last page didn't load; empty if it did.
  const std::string& error() const { return this->error_; }

  // For the tests (dev_tools.yaml): the levels' titles, and the current level
  // with up to 8 of its loaded items from `start` (counted in the window; an
  // API response is cut at about 5 KB). `selected` and `base` count from the
  // level's first item.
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
    root["base"] = level->base;
    root["selected"] = level->selected;
    root["total"] = level->total;
    JsonArray letters = root["letters"].to<JsonArray>();
    for (const Letter& entry : level->letters) {
      JsonArray pair = letters.add<JsonArray>();
      pair.add(entry.letter);
      pair.add(entry.start);
    }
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
    this->wanted_index_ = {};
    this->want_(this->levels_.back());
  }

  Request request_(const Level& level) {
    Request request;
    request.seq = ++this->next_seq_;
    request.level = level.serial;
    request.source = level.source;
    request.id = level.id;
    request.type = level.type;
    return request;
  }

  // The page after the window.
  void want_(const Level& level) {
    this->wanted_ = this->request_(level);
    this->wanted_.offset = level.end();
    this->error_.clear();
  }

  // The page before the window.
  void want_before_(const Level& level) {
    this->wanted_ = this->request_(level);
    this->wanted_.offset = std::max(0, level.base - PAGE_SIZE);
    this->wanted_.limit = level.base - this->wanted_.offset;
    this->wanted_.before = true;
    this->error_.clear();
  }

  void want_index_(const Level& level) {
    this->wanted_index_ = this->request_(level);
    this->wanted_index_.kind = Request::INDEX;
    this->wanted_index_.offset = level.index_offset;
    this->wanted_index_.limit = INDEX_CHUNK;
  }

  // A letter index chunk came: {l: [[letter, index], ...], n: items}.
  void add_index_(Level& level, JsonVariantConst chunk) {
    const int offset = this->done_.offset;
    for (JsonArrayConst entry : chunk["l"].as<JsonArrayConst>()) {
      level.letters_found.push_back(
          {json_string(entry[0]), offset + entry[1].as<int>()});
    }
    const int count = chunk["n"].as<int>();
    level.letters = clean_letters(level.letters_found, offset + count);
    if (count < this->done_.limit) {
      level.total = offset + count;
      level.index_offset = -2;
      if (level.end() >= level.total) level.complete = true;
    } else {
      level.index_offset = offset + count;
      this->want_index_(level);
    }
    ESP_LOGD(TAG, "Letter index: %d letters, %s %d items",
             (int)level.letters.size(), level.total >= 0 ? "all" : "so far",
             level.total >= 0 ? level.total : level.index_offset);
  }

  // MA's letter index came: {m: [[letter, offset], ...]}, in MA's order. It
  // has no item count, so total stays unknown; a short page still tells the
  // end. Anything unusable falls back to get_library's names.
  void add_ma_index_(Level& level, JsonVariantConst reply) {
    std::vector<Letter> letters;
    int last = -1;
    for (JsonArrayConst entry : reply["m"].as<JsonArrayConst>()) {
      const std::string letter = json_string(entry[0]);
      if (letter.empty() || !entry[1].is<int>()) {
        letters.clear();
        break;
      }
      const int start = entry[1].as<int>();
      if (start < last || start < 0) {
        letters.clear();
        break;
      }
      last = start;
      letters.push_back({letter, start});
    }
    if (letters.empty()) {
      this->fall_back_index_(level, "no letters in the reply");
      return;
    }
    level.letters = std::move(letters);
    level.index_offset = -2;
    ESP_LOGI(TAG, "Letter index from Music Assistant: %d letters",
             (int)level.letters.size());
  }

  // MA's letter index failed: build it from get_library's names instead,
  // and don't ask MA again until the root is opened again.
  void fall_back_index_(Level& level, const std::string& why) {
    ESP_LOGW(TAG, "Music Assistant's letter index failed (%s); using names",
             why.c_str());
    this->ma_index_failed_ = true;
    level.index_offset = 0;
    this->want_index_(level);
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

  // The level the call just finished was for, or null if it has been left
  // (or, for a page, its window has moved).
  Level* level_for_reply_() {
    Level* level = this->top_();
    bool fits = level != nullptr && level->serial == this->done_.level;
    if (fits && this->done_.kind == Request::PAGE) {
      fits = this->done_.before
                 ? this->done_.offset + this->done_.limit == level->base
                 : this->done_.offset == level->end();
    }
    if (!fits) {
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
  Request wanted_index_;
  Request in_flight_;
  Request done_;  // the call whose reply is being handled
  uint32_t next_seq_ = 0;
  uint32_t next_serial_ = 0;
  std::string error_;
  bool ma_index_ = false;
  bool ma_index_failed_ = false;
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
