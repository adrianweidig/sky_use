// Input invariants shared by stream.cpp and the no-desktop fixture.
#pragma once
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace skyuse_input {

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
