// Standalone C++20 logic checks. No Win32, display, capture or input calls.
#include "../scripts/input_logic.h"
#include <cassert>
#include <limits>
#include <string>
#include <vector>

using namespace skyuse_input;
using namespace std::literals;

int main() {
    const Recipient bindingTarget{5,21,143,12,95,1031};
    assert(bindingTarget.binding()==L"5.21.143.12.95.1031");
    for (const auto& other : {Recipient{6,21,143,12,95,1031},Recipient{5,22,143,12,95,1031},
            Recipient{5,21,144,12,95,1031},Recipient{5,21,143,13,95,1031},Recipient{5,21,143,12,96,1031},
            Recipient{5,2,1143,12,95,1031},Recipient{5,21,0,12,95,1031},
            Recipient{5,21,143,12,95,1033},Recipient{5,21,143,12,95,0}}) {
        assert(bindingTarget.binding()!=other.binding());
    }
    assert(Recipient{}.binding().empty());
    // Every possible interruption point in a shortcut, single character
    // or supplementary pair. Simulate the input queue independently.
    for(bool literal:{false,true})for(std::size_t count=1;count<=(literal?2u:3u);++count){
        const auto total=count*2;
        for(std::size_t sent=0;sent<=total;++sent){
            std::vector<std::size_t> held;
            for(std::size_t j=0;j<sent;++j){
                if(literal?!(j&1):j<count)held.push_back(j);
                else held.pop_back();
            }
            releaseOutstanding(total,sent,literal,[&](std::size_t index){
                assert(!held.empty() && held.back()==index);
                held.pop_back();
            });
            assert(held.empty());
        }
    }
    releaseOutstanding(4,5,false,[](std::size_t){assert(false);});
    releaseOutstanding(3,1,true,[](std::size_t){assert(false);});
    LiteralCadence pace;
    for(int i=1;i<=21;++i)
        assert(pace.delay(false,true,-4,90)==(i>=16?8u:i>=8?4u:i>=4?1u:0u));
    assert(pace.delay(false,true,-3,90)==0 && pace.pending==1);
    assert(pace.delay(false,true,-3,100)==0 && pace.pending==1);
    for(int i=2;i<=17;++i)
        assert(pace.delay(false,false,999,999)==(i%8==0?2u:0u));
    assert(!pace.visible && pace.x==0 && pace.y==0);
    assert(pace.delay(false,true,-3,100)==0 && pace.pending==1);
    assert(pace.delay(true,true,-1,90)==15 && pace.delay(true,false,0,0)==15);
    assert(pinnedAxis(1920,1920,1920,1919,1919));
    assert(pinnedAxis(-1920,-1920,-1920,-1920,-1920));
    assert(!pinnedAxis(1920,1920,1920,1919,1920)); // would move the pointer
    assert(!pinnedAxis(1919,1920,1920,1919,1919));
    assert(!pinnedAxis(1920,1920,1920,1918,1918));
    assert(!pinnedAxis(1919,1919,1920,1919,1919));

    assert(gameControl(1,32,0) && gameControl(1,32,180));
    assert(gameControl(1,'E',0) && gameControl(1,'E',180) && !gameControl(1,'E',181));
    for (auto k : "WASD"sv) {
        assert(gameControl(1,k,300));
        assert(!gameControl(1,k,0));
    }
    assert(!gameControl(2,32,0) && !gameControl(2,'W',300));
    assert(!gameControl(1,'X',300) && !gameControl(1,13,0));
    constexpr GamePane safe{true,true,true,true,true,false,false,false,false};
    static_assert(safe.acceptsControl());
    for (auto field : {&GamePane::sameWindow,&GamePane::sameProcess,&GamePane::pane,
                       &GamePane::focused,&GamePane::enabled,&GamePane::password,
                       &GamePane::value,&GamePane::text,&GamePane::children}) {
        auto changed=safe;
        changed.*field=!(changed.*field);
        assert(!changed.acceptsControl());
    }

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
