#pragma once
#include "video_encoder.h"

// Box uses window-relative physical pixels from the current Feed.
struct VideoChannel {
    Box region;
    skyuse::video::Options options;
    skyuse::video::InputPath preferred;
    unsigned token,frame=0;
    double first=0,next=0;
    bool upload=false;
    std::unique_ptr<skyuse::video::Encoder> encoder;
};
