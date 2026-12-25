// Standalone C++20 logic checks. No Win32, display, capture or input calls.
#include "../scripts/input_logic.h"
#include <cassert>
#include <limits>
#include <string>

using namespace skyuse_input;
using namespace std::literals;

int main() {
    // PRs 2754, 2785. Primary/secondary are logical. Keep a press and release
    // paired even if the primary-button preference changes during a drag.
    for (bool swapped : {false,true}) {
        assert(physicalRight(false,swapped,false,false) == swapped);
        assert(physicalRight(true,swapped,false,false) == !swapped);
        assert(physicalRight(false,!swapped,true,swapped) == swapped);
        assert(!foreignPress(!swapped,swapped,true,swapped));
        assert(foreignPress(swapped,!swapped,true,swapped));
        assert(foreignPress(true,true,false,swapped));
    }

    // #748. Signed physical monitor bounds are half open.
    assert(onScreen(-1920,-360,1920,1080,-1920,-360));
    assert(onScreen(-1920,-360,1920,1080,-1,719));
    assert(!onScreen(-1920,-360,1920,1080,0,719));
    assert(!onScreen(-1920,-360,1920,1080,-1920,720));
    assert(!onScreen(0,0,0,0,0,0));

    // PR 2817. Session mismatch and higher target integrity are independent denials.
    assert(sameAccess(8192,8192,2,2));
    assert(sameAccess(8192,4096,2,2));
    assert(!sameAccess(8192,12288,2,2));
    assert(!sameAccess(8192,8192,2,3));

    // #939. Reject malformed or partial lines before submitting the first scalar.
    auto sample = u"Ä\U0001F632Z"sv;
    assert(validText(sample) && unitSize(sample,0)==1 && unitSize(sample,1)==2 && unitSize(sample,3)==1);
    assert(!validText(u""sv) && !validText(u"ok\n"sv) && !validText(u"ok\u0085"sv));
    for(auto line : {std::u16string{u'a',0xd800}, std::u16string{0xdc00},
                     std::u16string{0xd800,u'a'}, std::u16string(4097,u'x')})
        assert(!validText(std::u16string_view(line)));
    assert(validText(std::u16string_view(std::u16string(4096,u'x'))));

    // #1733. The second image was buffered before dispatch and must not count.
    FrameClock clock;
    assert(clock.accept(11.,12.));
    clock.after(15.);
    assert(!clock.accept(13.,16.));
    assert(!clock.accept(15.,17.));
    assert(!clock.accept(19.,18.));
    assert(!clock.accept(std::numeric_limits<double>::quiet_NaN(),19.));
    assert(clock.accept(18.,19.));
    assert(!clock.accept(18.,20.));
    assert(!clock.accept(17.,21.));
    clock.after(22.);
    clock.after(21.);
    assert(!clock.accept(21.5,23.));
    assert(clock.accept(23.,24.));

    // WGC can report a future presentation time on the same QPC clock.
    FrameClock display;
    assert(display.acceptPresentation(113.6915,100.0));
    assert(display.latest <= 100.0 && display.latest > 99.999);
    assert(display.acceptPresentation(130.35,116.8));
    assert(!display.acceptPresentation(130.35,120.));
    display.after(141.);
    assert(!display.acceptPresentation(147.,152.)); // queued from about 133 ms
    assert(!display.acceptPresentation(145.,153.));
    assert(display.acceptPresentation(164.,154.));
    assert(display.latest > 141. && display.latest <= 154.);
    assert(!display.acceptPresentation(245.,160.)); // excessive clock error
    assert(!display.acceptPresentation(181.,std::numeric_limits<double>::quiet_NaN()));
    assert(!display.acceptPresentation(std::numeric_limits<double>::infinity(),168.));
    assert(display.acceptPresentation(181.,168.)); // rejected values do not poison the clock
    FrameClock normal;
    assert(normal.acceptPresentation(10.,12.));
    assert(normal.maxLead == 0 && normal.latest == 10.);
    normal.after(12.);
    assert(!normal.acceptPresentation(11.,13.));
    assert(normal.acceptPresentation(14.,15.));
}
