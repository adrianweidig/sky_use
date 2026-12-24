// Generic connected visual components and image moments from one BGRA frame.
// No application state, trained templates, user configuration, input or file access.
#include <cstdint>
#include <algorithm>
#include <vector>
#include <cmath>
#include <array>
using std::max;
using std::min;
using std::vector;
struct Pixel { uint8_t b,g,r,a; };
struct Blob {
    float x,y,w,h,red,green,blue,count,orientation,elongation,skew,contrast,density,edge;
};
struct Point {int x,y;};
struct Extractor {
    vector<unsigned char> mask;
    vector<int> seeds, component;
    static int dist(Pixel a, Pixel b) {
        return max({abs(int(a.r)-b.r),abs(int(a.g)-b.g),abs(int(a.b)-b.b)});
    }
    static int median(std::array<int,256>& hist,int n) {
        int f=0; for(int i=0;i<256;i++){f+=hist[i];if(f>n/2)return i;}return 0;
    }
    int run(const Pixel* im,int w,int h, Blob* out,int capacity,int contrast){
        // Estimate surface polarity from the image. Use local edge responses
        // for regions whose background differs from the dominant surface.
        std::array<int,256> r{},g{},b{};
        int n=0;
        for(int y=3;y<h;y+=9)for(int x=3;x<w;x+=9){
            auto p=im[y*w+x];r[p.r]++;g[p.g]++;b[p.b]++;n++;
        }
        Pixel bg{uint8_t(median(b,n)),uint8_t(median(g,n)),uint8_t(median(r,n)),255};
        mask.assign(size_t(w)*h,0);
        seeds.clear();
        for(int y=2;y<h-2;y++){
            const int end=(y+1)*w-2;
            for(int j=y*w+2;j<end;j++){
                Pixel p=im[j];
                int delta=dist(p,bg);
                if(delta<contrast/2)continue;
                int edge=max(max(dist(p,im[j-2]),dist(p,im[j+2])),
                             max(dist(p,im[j-2*w]),dist(p,im[j+2*w])));
                if(edge<contrast)continue;
                mask[j]=uint8_t(edge);seeds.push_back(j);
            }
        }
        int count=0;
        for(int k:seeds){
            if(!mask[k])continue;
            int x0=w,x1=0,y0=h,y1=0;
            double sx=0,sy=0,xx=0,xy=0,yy=0;
            double cr=0,cg=0,cb=0,ct=0,total=0;
            component.clear();component.push_back(k);mask[k]=0;
            for(size_t j=0;j<component.size();j++){
                int m=component[j],x=m%w,y=m/w;
                auto p=im[m];
                x0=min(x,x0);x1=max(x,x1);y0=min(y,y0);y1=max(y,y1);
                int d=dist(p,bg);double wt=double(d)*d;
                sx+=x;sy+=y;xx+=x*x;xy+=x*y;yy+=y*y;
                total+=wt;cr+=p.r*wt;cg+=p.g*wt;cb+=p.b*wt;ct+=d;
                for(int q:{m-w-1,m-w,m-w+1,m-1,m+1,m+w-1,m+w,m+w+1}){
                    if(!mask[q])continue;
                    component.push_back(q);mask[q]=0;
                }
            }
            int width=x1-x0+1,height=y1-y0+1;
            if(component.size()<6 || max(width,height)<4 || total==0)continue;
            double len=double(component.size());
            sx/=len;sy/=len;
            xx=xx/len-sx*sx;xy=xy/len-sx*sy;yy=yy/len-sy*sy;
            double theta=.5*atan2(2*xy,xx-yy);
            double diff=hypot(xx-yy,2*xy),outline=diff/max(1e-8,xx+yy);
            double ux=cos(theta),uy=sin(theta);
            double sum=0,var=0;
            for(int m:component){
                double projection=(m%w-sx)*ux+(m/w-sy)*uy;
                sum+=projection*projection*projection;
                var+=projection*projection;
            }
            double skew=sum/len/pow(max(.001,var/len),1.5);
            if(skew<0)theta=atan2(-uy,-ux);
            // Retain a little of the mass centre when the bounding box is noisy.
            out[count++]={float(.7*((x0+x1)*.5)+.3*sx+.5),float(.7*((y0+y1)*.5)+.3*sy+.5),
                float(width),float(height),float(cr/total),float(cg/total),float(cb/total),
                float(len),float(theta),float(outline),float(abs(skew)),float(ct/len),
                float(len/(width*height)),float(x0<=2||y0<=2||x1>=w-3||y1>=h-3)};
            if(count==capacity)break;
        }
        return count;
    }
};
extern "C" __declspec(dllexport) int __stdcall features(const Pixel* p, unsigned bytes,
        int w,int h,Blob* out,int capacity,int contrast) noexcept{
    if(!p||!out||w<8||h<8||w>16384||h>16384||size_t(w)*h*4>bytes||
       capacity<=0||capacity>32768||contrast<5||contrast>255)return -1;
    try{
        static thread_local Extractor view;
        return view.run(p,w,h,out,capacity,contrast);
    }catch(...){return -1;}
}
