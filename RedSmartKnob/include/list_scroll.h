#pragma once

// Drag-to-scroll for a list shown a row at a time (the Library page, issue
// #66). While a finger drags up or down, the list follows it a row per row
// height dragged; let go with a flick and it coasts on, slowing to a stop. A
// fast flick coasts by first letter instead of by row.
//
// It only counts steps: the caller takes them (take_steps) and moves its
// selection, a row or a letter per step (by_letter). Times are in ms, from
// millis(). No LVGL here, so tests/cpp can check it.

#include <cmath>
#include <cstdint>
#include <cstdlib>

namespace redsmartknob::list_scroll {

// Everything here is in rows and ms but the row height: the one setting
// that depends on the screen, so it carries over to other screen sizes.
struct Config {
  int row_height = 46;  // px dragged per row: the list's row pitch
  // A press may move this far and still be a tap.
  float slop_rows = 0.25f;
  // Speed at release (rows/ms) to coast (5.5 rows/s), and to coast by
  // letter (28 rows/s; on silverpuck2 and redknob2, hard flicks read 25 to
  // 50 rows/s).
  float fling_min = 0.0055f;
  float letter_min = 0.028f;
  // Rows of coasting each letter step takes.
  float rows_per_letter = 3.0f;
  // How fast coasting slows: its speed falls by e every tau_ms.
  float tau_ms = 350.0f;
  // Coasting ends below this speed, in rows/ms.
  float stop_speed = 0.001f;
  // The release speed is measured over the drag's last this many ms; none if
  // the finger was last read longer ago than stale_ms.
  uint32_t velocity_window_ms = 80;
  uint32_t stale_ms = 250;
};

enum class Mode : uint8_t {
  IDLE,      // no finger, not coasting
  PRESSED,   // a finger down, not dragging (yet)
  DRAGGING,  // the list follows the finger
  COASTING,  // after a flick
};

class Scroller {
 public:
  explicit Scroller(Config config = {}) : config_(config) {}

  // The list's row pitch on screen, in px.
  void set_row_height(int px) {
    if (px > 0) this->config_.row_height = px;
  }

  // A finger comes down. One that catches a coasting list stops it, and drags
  // from there: it isn't a tap. A flick from there the same way adds to the
  // speed it had: flick again to go faster, and on into letters.
  void press(int x, int y, uint32_t now) {
    const bool caught = this->mode_ == Mode::COASTING;
    this->caught_speed_ = 0;
    this->caught_by_letter_ = false;
    if (caught) {
      this->caught_speed_ =
          this->by_letter_ ? this->velocity_ * this->config_.rows_per_letter
                           : this->velocity_;
      this->caught_by_letter_ = this->by_letter_;
    }
    this->mode_ = caught ? Mode::DRAGGING : Mode::PRESSED;
    this->moved_ = caught;
    this->sideways_ = false;
    this->by_letter_ = false;
    this->press_x_ = x;
    this->press_y_ = y;
    this->origin_ = (float)this->taken_;
    this->pos_ = this->origin_;
    this->velocity_ = 0;
    this->samples_ = 0;
    this->sample_(y, now);
  }

  // The finger moves. Past the slop, mostly up or down starts a drag; mostly
  // sideways is left to the page's swipe left and right.
  void move(int x, int y, uint32_t now) {
    if (this->mode_ != Mode::PRESSED && this->mode_ != Mode::DRAGGING) return;
    const int dx = x - this->press_x_;
    const int dy = y - this->press_y_;
    const float slop = this->config_.slop_rows * this->config_.row_height;
    if (this->mode_ == Mode::PRESSED && !this->sideways_) {
      if (std::abs(dy) > slop && std::abs(dy) >= std::abs(dx)) {
        this->mode_ = Mode::DRAGGING;
        this->moved_ = true;
      } else if (std::abs(dx) > slop) {
        this->sideways_ = true;
        this->moved_ = true;
      }
    }
    this->sample_(y, now);
    // Finger up moves the list up: the selection goes down it.
    if (this->mode_ == Mode::DRAGGING)
      this->pos_ = this->origin_ - (float)dy / this->config_.row_height;
  }

  // The finger lifts. True if the list coasts on.
  bool release(uint32_t now) {
    if (this->mode_ != Mode::DRAGGING) {
      this->mode_ = Mode::IDLE;
      return false;
    }
    // rows/ms, + down the list
    float speed = this->release_speed_(now) / this->config_.row_height;
    this->mode_ = Mode::IDLE;
    bool by_letter = false;
    if (std::fabs(speed) >= this->config_.fling_min &&
        speed * this->caught_speed_ > 0) {
      // Flicked on the way it was going: faster, and still by letter.
      speed += this->caught_speed_;
      by_letter = this->caught_by_letter_;
    }
    this->last_speed_ = speed;
    return this->fling(speed, now, by_letter);
  }

  // Coasts as after a flick at `speed` rows/ms (+ down the list), from the
  // step reached; by letter if that fast, or `by_letter`. False if it is too
  // slow to coast.
  bool fling(float speed, uint32_t now, bool by_letter = false) {
    if (std::fabs(speed) < this->config_.fling_min) return false;
    this->pos_ = (float)this->taken_;
    this->velocity_ = speed;
    this->by_letter_ =
        by_letter || std::fabs(speed) >= this->config_.letter_min;
    if (this->by_letter_) this->velocity_ /= this->config_.rows_per_letter;
    this->mode_ = Mode::COASTING;
    this->last_tick_ = now;
    return true;
  }

  // Moves a coasting list on to `now`. False once it has stopped (or isn't
  // coasting).
  bool tick(uint32_t now) {
    if (this->mode_ != Mode::COASTING) return false;
    const float dt = (float)(now - this->last_tick_);
    this->last_tick_ = now;
    // Exact for a speed that decays exponentially over dt.
    const float decay = std::exp(-dt / this->config_.tau_ms);
    this->pos_ += this->velocity_ * this->config_.tau_ms * (1 - decay);
    this->velocity_ *= decay;
    const float stop = this->by_letter_ ? this->config_.stop_speed /
                                              this->config_.rows_per_letter
                                        : this->config_.stop_speed;
    if (std::fabs(this->velocity_) < stop) {
      this->mode_ = Mode::IDLE;
      return false;
    }
    return true;
  }

  // Ends coasting (the list hit an end, the knob turned, the level changed).
  void stop() {
    if (this->mode_ == Mode::COASTING) this->mode_ = Mode::IDLE;
    this->pos_ = (float)this->taken_;
    this->velocity_ = 0;
  }

  // The steps to move the selection by since the last call: + down the list.
  // A row each, or a letter each while coasting by_letter().
  int take_steps() {
    const int target = (int)std::lround(this->pos_);
    const int steps = target - this->taken_;
    this->taken_ = target;
    return steps;
  }

  Mode mode() const { return this->mode_; }
  bool by_letter() const { return this->by_letter_; }
  // The press in progress (or the last) dragged, swiped or caught a coasting
  // list: a click or long press it ends in is not a tap.
  bool moved() const { return this->moved_; }
  // The last drag's speed as the finger lifted, in rows/ms (+ for finger
  // up), with that of a coast it caught, for the log.
  float release_speed() const { return this->last_speed_; }

 protected:
  struct Sample {
    int y;
    uint32_t t;
  };

  void sample_(int y, uint32_t now) {
    // Keep the newest few, oldest first.
    if (this->samples_ == MAX_SAMPLES) {
      for (int i = 1; i < MAX_SAMPLES; i++)
        this->sample_buf_[i - 1] = this->sample_buf_[i];
      this->samples_--;
    }
    this->sample_buf_[this->samples_++] = {y, now};
  }

  // px/ms over the drag's last velocity_window_ms, + for finger up: from the
  // newest sample back to the oldest within the window, or at least the one
  // before it, as a slow loop (a long redraw) reads the finger seldom. A
  // finger held still reads the same y over and over, which gives 0; so does
  // a last reading older than stale_ms.
  float release_speed_(uint32_t now) const {
    if (this->samples_ < 2) return 0;
    const Sample& last = this->sample_buf_[this->samples_ - 1];
    if (now - last.t > this->config_.stale_ms) return 0;
    int first = this->samples_ - 2;
    while (first > 0 && last.t - this->sample_buf_[first - 1].t <=
                            this->config_.velocity_window_ms)
      first--;
    const Sample& from = this->sample_buf_[first];
    if (last.t == from.t) return 0;
    return (float)(from.y - last.y) / (float)(last.t - from.t);
  }

  static constexpr int MAX_SAMPLES = 8;

  Config config_;
  Mode mode_ = Mode::IDLE;
  bool moved_ = false;
  bool sideways_ = false;
  bool by_letter_ = false;
  int press_x_ = 0;
  int press_y_ = 0;
  float origin_ = 0;      // pos_ when the drag started
  float pos_ = 0;         // in steps; only the difference to taken_ matters
  int taken_ = 0;         // steps handed out so far
  float velocity_ = 0;    // steps/ms, while coasting
  float last_speed_ = 0;  // rows/ms, at the last release
  // The speed (rows/ms) of the coast this press caught, if it did.
  float caught_speed_ = 0;
  bool caught_by_letter_ = false;
  uint32_t last_tick_ = 0;
  Sample sample_buf_[MAX_SAMPLES] = {};
  int samples_ = 0;
};

}  // namespace redsmartknob::list_scroll
