#pragma once
#include <algorithm>
#include <array>
#include <cmath>

// Per feed. Never render an additional frame to collect a timing. A new
// geometry starts a fresh comparison on that feed's own D3D11 device.
namespace skyuse::edges {
class LayoutRoute {
    std::array<unsigned,4> geometry{};
    std::array<double,3> fused{}, separate{};
    unsigned seen=0;
    bool disabled=false, preferred=false;
    static double middle(std::array<double,3> samples) {
        std::sort(samples.begin(),samples.end());
        return samples[1];
    }
public:
    bool choose(unsigned sw,unsigned sh,unsigned w,unsigned h,bool warp) {
        const std::array<unsigned,4> key{sw,sh,w,h};
        if(key!=geometry) {
            geometry=key;
            seen=0;
            preferred=false;
        }
        if(disabled || warp || w*h<128*1024)return false;
        return seen<8 ? seen%2==0 : preferred;
    }
    bool checkMask() const {return seen==0;}
    void disable(){disabled=true;preferred=false;}
    void note(bool combined,double elapsedMs) {
        if(disabled || seen>=8 || !std::isfinite(elapsedMs) || elapsedMs<=0 ||
           combined!=(seen%2==0))return;
        if(seen>=2)(combined?fused:separate)[(seen-2)/2]=elapsedMs;
        if(++seen==8)preferred=middle(fused)+.01 < middle(separate)*.95;
    }
};
}
