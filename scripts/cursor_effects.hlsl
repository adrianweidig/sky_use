// SkyUse's own arrow artwork is supplied as a premultiplied BGRA atlas.
// The target is a separate square surface. No capture texture is read.
cbuffer Effects : register(b0) {
    float4 style;          // edge, ring phase [0,1], pressed, opacity
    float4 options;        // blue, ring count, trail count, reserved
    float4 trail[5];       // relative endpoint, strength at start and end
};
Texture2D<float4> arrows : register(t0);

float4 vertex(uint id : SV_VertexID) : SV_Position {
    float2 uv = float2((id << 1) & 2, id & 2);
    return float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
}

float4 over(float4 front, float4 back) {
    return front + (1 - front.a)*back;
}

float band(float distance, float outer, float width, float pixels) {
    return saturate(.5 + min(outer - distance, distance - outer + width) * pixels);
}

float4 pulse(float radius, float phase, float pixels) {
    if (phase < 0 || phase >= 1) return 0;
    float delta = radius - (4.8 + 23.5 * (1 - (1 - phase)*(1 - phase)));
    float a = band(delta,1.6,5.1,pixels)*.33;
    float3 col = float3(18,18,44);
    float b = band(delta,.7,3.55,pixels);
    col = lerp(col,float3(12,19,43),b);
    a = lerp(a,.5,b);
    float3 fill = options.x > 0 ? float3(82,206,255) : float3(255,76,164);
    b = band(delta,0,2.15,pixels);
    col = lerp(col,fill,b);
    a = lerp(a,1,b);
    b = band(delta,-.05,.72,pixels);
    col = lerp(col,float3(255,239,249),b);
    a = lerp(a,1,b) * (250.0/255.0) * pow(saturate(1 - phase),.75);
    return float4(col * (a / 255.0),a);
}

float4 pixel(float4 pos : SV_Position) : SV_Target {
    float edge = style.x;
    float2 p = pos.xy - edge*.5;
    float2 start = 0;
    float alpha = 0;
    [unroll]
    for (int i=0; i<5; ++i) {
        if (i<options.z) {
            float4 lineData = trail[i];
            float2 segment = lineData.xy - start;
            float t = saturate(dot(p-start,segment) / max(.0001,dot(segment,segment)));
            float strength = saturate(lerp(lineData.z,lineData.w,t));
            float width = max(.5,edge*.045*sqrt(strength));
            float cover = saturate(.5+width-length(p-start-t*segment));
            alpha = max(alpha,strength*cover*(176.0/255.0));
            start = lineData.xy;
        }
    }
    float4 layer = float4(float3(83,204,255) * (alpha / 255.0),alpha);
    if (options.y > 0) {
        float pixels = edge/68;
        float radius = length(p)/pixels;
        float4 ring = pulse(radius,style.y,pixels);
        if (options.y > 1) ring = over(pulse(radius,(style.y-.3)/.7,pixels),ring);
        layer = over(ring,layer);
    }
    int2 at = int2(pos.xy);
    at.y += (int)(edge*style.z);
    return over(arrows.Load(int3(at,0)),layer) * style.w;
}
