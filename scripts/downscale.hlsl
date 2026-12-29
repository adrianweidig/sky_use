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

uint rgbAt(uint2 pos) {
    uint tw,th;
    view.GetDimensions(tw,th);
    float2 texel=1.0/float2(tw,th);
    float2 span=extent/float2(size);
    float2 uv=(origin+(pos+0.5)*span)*texel;
    float2 r=clamp(span*.25,0,max((span-1)*.5,0))*texel;
    float3 c=view.SampleLevel(linearClamp,uv+r,0).rgb + view.SampleLevel(linearClamp,uv-r,0).rgb
           + view.SampleLevel(linearClamp,uv+float2(-r.x,r.y),0).rgb
           + view.SampleLevel(linearClamp,uv+float2(r.x,-r.y),0).rgb;
    uint3 v=(uint3)round(saturate(c*.25)*255);
    if(bgra) v=v.bgr;
    return v.x|(v.y<<8)|(v.z<<16);
}

#if defined(SKYUSE_LAYOUT)
// One pixel of overlap to the top and left of a workgroup. The origin of
// the approved crop is always zero in this coordinate system. Never sample
// outside the crop, including when a tile straddles the last row/column.
groupshared uint tile[9][9];
bool different(uint a, uint b) {
    int3 x=int3(a&255,(a>>8)&255,(a>>16)&255);
    int3 y=int3(b&255,(b>>8)&255,(b>>16)&255);
    return any(abs(x-y)>=24);
}
[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID, uint3 lane : SV_GroupThreadID) {
    uint2 pos=id.xy;
    uint x=lane.x+1, y=lane.y+1;
    bool inside=all(pos<size);
    uint pixel=0;
    if (inside) {
        pixel=rgbAt(pos);
        tile[y][x]=pixel;
        if (x==1 && pos.x>0) tile[y][0]=rgbAt(pos-uint2(1,0));
        if (y==1 && pos.y>0) tile[0][x]=rgbAt(pos-uint2(0,1));
    }
    GroupMemoryBarrierWithGroupSync();
    if (!inside) return;
    bool edge=false;
    if (pos.x>0 && pos.y>0)
        edge=different(pixel,tile[y][x-1]) || different(pixel,tile[y-1][x]);
    // Only the private layout pass uses the otherwise unused X byte.
    output[size.x*pos.y+pos.x]=pixel|(edge?0xff000000:0);
}
#else
[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (any(id.xy>=size)) return;
    output[size.x*id.y+id.x]=rgbAt(id.xy)|0xff000000;
}
#endif
