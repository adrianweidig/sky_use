// Input invariants shared by stream.cpp and the no-desktop fixture.
#pragma once
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace skyuse_input {

// For one reviewed keyboard action only. Keep the owner-local equality
// comparison independent of both window labels and the incoming command.
struct Recipient {
    std::uint32_t generation;
    std::uintptr_t window, field;
    std::uint32_t process, thread;
    std::uintptr_t layout;

    std::wstring binding() const {
        if (!generation || !window || !field || !process || !thread || !layout) return {};
        return std::to_wstring(generation) + L"." + std::to_wstring(window) + L"." +
               std::to_wstring(field) + L"." + std::to_wstring(process) + L"." +
               std::to_wstring(thread) + L"." + std::to_wstring(layout);
    }
};

// Recover only presses still outstanding after a partial keyboard batch.
// Text uses interleaved pairs. A shortcut presses modifiers first, then
// releases its keys in reverse order. No input is replayed here.
template<class Release>
constexpr void releaseOutstanding(std::size_t total,std::size_t sent,bool literal,Release release) {
    if(!total || (total&1) || sent>=total)return;
    if(literal) {
        if(sent&1)release(sent-1);
        return;
    }
    auto held=sent<total/2?sent:total-sent;
    while(held)release(--held);
}

// Delays are SkyUse's own small budget, not evidence of text insertion.
// Only the relative movement of a scoped caret is used. No text is read.
struct LiteralCadence {
    std::size_t pending = 0;
    std::int32_t x = 0, y = 0;
    bool visible = false;

    unsigned delay(bool richEdit, bool observed, std::int32_t left, std::int32_t top) {
        if (observed && (!visible || left != x || top != y)) pending = 0;
        visible = observed;
        x = observed ? left : 0;
        y = observed ? top : 0;
        ++pending;
        // Keep RichEdit's established minimum. Use bounded bursts when no
        // caret is provided. A hidden caret must never cause a busy wait.
        if (richEdit) return 15;
        if (!observed) return pending % 8 == 0 ? 2 : 0;
        if (pending >= 16) return 8;
        if (pending >= 8) return 4;
        return pending >= 4 ? 1 : 0;
    }
};

struct FrameClock {
    double latest = 0;
    double floor = 0;
    double presentation = 0;
    double maxLead = 0;
    static constexpr double maxPresentationLeadMs = 50;

    // WGC's compositor timestamp and the local input timestamp use QPC.
    // Never let an old frame waiting in a queue count as a new observation.
    bool accept(double captured, double received) {
        if (!std::isfinite(captured) || !std::isfinite(received) ||
            !(captured > floor && captured > latest && captured <= received))
            return false;
        latest = captured;
        return true;
    }

    // A WGC frame can carry the compositor's future presentation time.
    // On the ARM64 test desktop the frame arrived 13.69 ms before this
    // timestamp. Keep the high-water lead for this stream, so late delivery
    // cannot make a queued frame look newer than an intervening input.
    bool acceptPresentation(double source, double received) {
        if (!std::isfinite(source) || !std::isfinite(received) ||
            received <= 0 || source <= presentation || source - received > maxPresentationLeadMs)
            return false;
        const double lead = source - received;
        if (lead > maxLead) maxLead = lead;
        presentation = source;
        const double adjusted = source - maxLead;
        return accept(adjusted < received ? adjusted : received, received);
    }

    void after(double event) {
        if (event > floor) floor = event;
    }
};

// Mouse events and GetAsyncKeyState use physical buttons. Follow the user's
// primary-button setting but pair a drag release with its original press.
constexpr bool physicalRight(bool secondary, bool swapped, bool releasingDrag, bool heldRight) {
    return releasingDrag ? heldRight : secondary != swapped;
}

constexpr bool foreignPress(bool left, bool right, bool dragging, bool heldRight) {
    return (left && (!dragging || heldRight)) || (right && (!dragging || !heldRight));
}

constexpr bool sameAccess(unsigned long own, unsigned long target, unsigned long session, unsigned long other) {
    return session == other && target <= own;
}

// Only a single game control can use the verified root if UIA cannot
// resolve focus. Never extend this to typing or arbitrary shortcuts.
constexpr bool gameControl(unsigned count, double key, unsigned ttlMs) {
    return count == 1 && (key == 32 || (key == 'E' && ttlMs <= 180) ||
                          (ttlMs && (key == 'W' || key == 'A' || key == 'S' || key == 'D')));
}

struct GamePane {
    bool sameWindow, sameProcess, pane, focused, enabled, password, value, text, children;
    constexpr bool acceptsControl() const {
        return sameWindow && sameProcess && pane && focused && enabled &&
               !password && !value && !text && !children;
    }
};

// A zero-area ClipCursor rectangle has no interior. Windows can report
// the pinned physical pixel on the preceding edge of that rectangle.
constexpr bool pinnedAxis(long start, long end, long center, long current, long target) {
    return start == end && start == center && current == target &&
           (current == center || std::int64_t(current) == std::int64_t(center) - 1);
}

constexpr bool onScreen(std::int64_t left, std::int64_t top, std::int64_t width, std::int64_t height,
                        std::int64_t x, std::int64_t y) {
    return width > 0 && height > 0 && x >= left && y >= top && x - left < width && y - top < height;
}

// A SendInput call may contain one complete Unicode scalar, never half a pair.
// Validate the whole string before submitting its first record.
template<typename Char> constexpr std::size_t unitSize(std::basic_string_view<Char> text, std::size_t i) {
    if (i >= text.size()) return 0;
    const auto c = static_cast<std::uint16_t>(text[i]);
    if (c < 32 || (c >= 127 && c <= 159) || (c >= 0xdc00 && c <= 0xdfff)) return 0;
    if (c < 0xd800 || c > 0xdbff) return 1;
    if (i + 1 == text.size()) return 0;
    const auto next = static_cast<std::uint16_t>(text[i + 1]);
    return next >= 0xdc00 && next <= 0xdfff ? 2 : 0;
}

template<typename Char> constexpr bool validText(std::basic_string_view<Char> text) {
    if (text.empty() || text.size() > 4096) return false;
    for (std::size_t i = 0; i < text.size();) {
        auto n = unitSize(text, i);
        if (!n) return false;
        i += n;
    }
    return true;
}
}  // namespace skyuse_input
