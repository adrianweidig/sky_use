// The same integer kernel targets Direct3D 12 and Vulkan. One output word
// holds four pixels. Padding bytes and the first row/column are always zero.
#ifdef __spirv__
[[vk::push_constant]] cbuffer Geometry { uint width; uint count; };
[[vk::binding(0,0)]]
#else
cbuffer Geometry : register(b0) { uint width; uint count; };
#endif
StructuredBuffer<uint> pixels : register(t0);
#ifdef __spirv__
[[vk::binding(1,0)]]
#endif
RWStructuredBuffer<uint> edges : register(u1);

bool different(uint a, uint b) {
    int3 x = int3(a & 255, (a>>8) & 255, (a>>16) & 255);
    int3 y = int3(b & 255, (b>>8) & 255, (b>>16) & 255);
    return any(abs(x-y) >= 24);
}

[numthreads(128,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    uint first = 4*id.x;
    if (first >= count) return;
    uint mask = 0;
    [unroll] for (uint j=0; j<4; ++j) {
        uint i = first + j;
        if (i < count && i > width && i%width != 0) {
            uint a = pixels[i];
            if (different(a,pixels[i-1]) || different(a,pixels[i-width]))
                mask |= 255u << (j*8);
        }
    }
    edges[id.x] = mask;
}
