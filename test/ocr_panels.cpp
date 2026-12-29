// Feed the production Windows reader synthetic BGRA bands on stdin.
// Defaults to the established 384 x 80 format. Optional width and height
// permit full artificial dialogs in an isolated offline evaluation.
// No desktop session, window capture, input, model access or file access.
#include "../scripts/stream.cpp"
#include <iostream>
#include <fcntl.h>
#include <io.h>
#include <charconv>

static int extent(const char* value) {
    int number=0;
    auto end=value+std::strlen(value);
    auto parsed=std::from_chars(value,end,number);
    if(parsed.ec!=std::errc{} || parsed.ptr!=end || number<8 || number>4096)return 0;
    return number;
}

int main(int argc,char** argv) {
    try {
        if(argc!=1 && argc!=3)return 2;
        int width=argc==1?384:extent(argv[1]);
        int height=argc==1?80:extent(argv[2]);
        if(!width || !height || width*height>4000000)return 2;
        winrt::init_apartment(winrt::apartment_type::multi_threaded);
        if (_setmode(_fileno(stdin), _O_BINARY) < 0) return 1;
        Image band;
        band.b = {0, 0, width, height};
        band.pixels.resize(width * height * 4);
        auto bytes = static_cast<std::streamsize>(band.pixels.size());
        while (std::cin.read(reinterpret_cast<char*>(band.pixels.data()), bytes)) {
            auto result = recognize(band).Stringify();
            std::cout << winrt::to_string(result) << std::endl;
        }
        return std::cin.eof() && std::cin.gcount() == 0 ? 0 : 2;
    } catch (winrt::hresult_error const& ex) {
        std::cerr << winrt::to_string(ex.message()) << std::endl;
        return 3;
    }
}
