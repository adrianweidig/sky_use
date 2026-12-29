// BGRA8 duplication surfaces are unrotated. Resolve orientation and reduce
// on the selected monitor's GPU, then copy only the requested BGRX preview.
Texture2D<float4> image : register(t0);
SamplerState linearClamp : register(s0);
RWTexture2D<uint> target : register(u0);
cbuffer OutputLayout : register(b0) {
    uint2 size;
    uint quarters;
    uint reserved;
};

[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (any(id.xy >= size)) return;
    float2 uv = (id.xy + .5) / float2(size);
    if (quarters == 1) uv = float2(uv.y, 1 - uv.x);
    if (quarters == 2) uv = 1 - uv;
    if (quarters == 3) uv = float2(1 - uv.y, uv.x);
    uint w, h;
    image.GetDimensions(w, h);
    float2 extent = (quarters & 1) ? float2(size.yx) : float2(size);
    float2 pixel = 1.0 / float2(w, h);
    float2 r = max(0, min(.25 / extent, .5 / extent - .5 * pixel));
    float3 value = image.SampleLevel(linearClamp,uv+r,0).rgb + image.SampleLevel(linearClamp,uv-r,0).rgb
                 + image.SampleLevel(linearClamp,uv+float2(-r.x,r.y),0).rgb
                 + image.SampleLevel(linearClamp,uv+float2(r.x,-r.y),0).rgb;
    uint3 bgr = (uint3)round(saturate(value.bgr * .25) * 255);
    target[id.xy] = bgr.x | bgr.y << 8 | bgr.z << 16 | 0xff000000;
}
