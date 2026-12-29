// Input matches the 320 x 192 RGBX downscale pass. Each group corresponds
// to one 8 x 8 BOX sample. Match the two integer rounding steps of Pillow.
RWStructuredBuffer<uint> currentFrame : register(u0);
RWStructuredBuffer<uint> previousFrame : register(u1);
RWStructuredBuffer<uint> cells : register(u2);
groupshared uint difference[64];

void report(uint2 cell, uint score) {
    InterlockedMax(cells[cell.y * 10 + cell.x], score);
}

[numthreads(8,8,1)]
void main(uint3 group : SV_GroupID, uint3 lane : SV_GroupThreadID,
          uint3 pos : SV_DispatchThreadID, uint index : SV_GroupIndex) {
    uint i = pos.y * 320 + pos.x;
    uint a = currentFrame[i], b = previousFrame[i];
    previousFrame[i] = a;
    int3 rgb = int3(a & 255, (a>>8) & 255, (a>>16) & 255);
    int3 old = int3(b & 255, (b>>8) & 255, (b>>16) & 255);
    int3 d = abs(rgb-old);
    difference[index] = max(d.r, max(d.g,d.b));
    GroupMemoryBarrierWithGroupSync();
    if (lane.x == 0) {
        uint total = 4;
        [unroll] for (uint j=0; j<8; ++j) total += difference[index+j];
        difference[index] = total >> 3;
    }
    GroupMemoryBarrierWithGroupSync();
    if (index == 0) {
        uint total = 4;
        [unroll] for (uint k=0; k<64; k+=8) total += difference[k];
        uint score = total >> 3;
        // The 5 x 5 maximum filter is centered at (4*x+2, 4*y+2).
        // A sample on a shared edge contributes to both adjacent cells.
        uint2 cell = group.xy / 4;
        bool left = group.x > 0 && (group.x & 3) == 0;
        bool above = group.y > 0 && (group.y & 3) == 0;
        report(cell, score);
        if (left) report(cell - uint2(1,0), score);
        if (above) report(cell - uint2(0,1), score);
        if (left && above) report(cell-1, score);
    }
}
