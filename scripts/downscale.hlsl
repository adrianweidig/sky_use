// Four bilinear taps limit aliasing on 4K windows. Never sample outside the ROI.
Texture2D<float4> view : register(t0);
SamplerState linearClamp : register(s0);
RWStructuredBuffer<uint> output : register(u0);
cbuffer Layout : register(b0) {
    float2 origin;
    float2 extent;
    uint2 size;
    uint bgra;
    uint unused;
};

[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (any(id.xy>=size)) return;
    uint tw,th;
    view.GetDimensions(tw,th);
    float2 texel=1.0/float2(tw,th);
    float2 span=extent/float2(size);
    float2 uv=(origin+(id.xy+0.5)*span)*texel;
    float2 r=clamp(span*.25,0,max((span-1)*.5,0))*texel;
    float3 c=view.SampleLevel(linearClamp,uv+r,0).rgb + view.SampleLevel(linearClamp,uv-r,0).rgb
           + view.SampleLevel(linearClamp,uv+float2(-r.x,r.y),0).rgb
           + view.SampleLevel(linearClamp,uv+float2(r.x,-r.y),0).rgb;
    uint3 v=(uint3)round(saturate(c*.25)*255);
    if(bgra) v=v.bgr;
    output[size.x*id.y+id.x]=v.x|(v.y<<8)|(v.z<<16)|0xff000000;
}
