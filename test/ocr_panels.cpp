// Feed the production Windows reader synthetic 384 x 80 BGRA bands on stdin.
// No desktop session, window capture, input, model access or file access.
#include "../scripts/stream.cpp"
#include <iostream>
#include <fcntl.h>
#include <io.h>

int main() {
    try {
        winrt::init_apartment(winrt::apartment_type::multi_threaded);
        if (_setmode(_fileno(stdin), _O_BINARY) < 0) return 1;
        Image band;
        band.b = {0, 0, 384, 80};
        band.pixels.resize(384 * 80 * 4);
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
