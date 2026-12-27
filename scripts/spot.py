#!/usr/bin/env python3
# 作者 xiaoma，© 2026 保留所有权利。个人免费使用，不可商用，条款见 LICENSE.txt
"""部位烫印：把照片里某些部位变成会反光的金属，颜色还是照片自己的。
  spot.py prep  照片 工作目录 格式     生成 photo.png 和带坐标的 grid.png。格式由用户选：A iPhone 实况图、B 安卓视频、C 都要（都带静态图）
  spot.py draft 工作目录               按 spot.json 圈范围、出检查图，不合格会说明怎么改
  spot.py make  工作目录 核对码         出成品：静态图（原尺寸），加上用户选的格式。临时换格式，就在最后加上字母
"""
import sys,os,io,re,json,math,zlib,shutil,subprocess
try:
    import numpy as np
    from PIL import Image,ImageDraw,ImageFilter,ImageFont,ImageOps,ImageCms
except ImportError:
    sys.exit('缺少 numpy 或 Pillow。装好再运行：python3 -m pip install numpy pillow imageio-ffmpeg（建议装在虚拟环境里）')
from shine import Shine,_n,_ss,_rot,D,live,ASK,is_fmt,save_fmt,load_fmt
Image.MAX_IMAGE_PIXELS=200_000_000
LUM=np.float32([.3,.55,.15])

# ---------- 十二种材质：怎么圈、怎么反光。数值是用几十张照片试出来的，不对 Agent 开放 ----------
# tol 颜色容差；dark/up 比取样点暗／亮时算多远；top 取样时只看附近最亮的一部分；hp 只要比周围亮的细节
# wave 大起伏 bump 顺着原图明暗起伏 sx 反光横向拉长 fine 颗粒细度 glow 鲜艳的颜色保亮（-1 看本身亮度） pale 浅色保亮 lift 暗面被光扫到时提亮多少
KIND={
 'solid':  dict(tol=30,dark=.45,up=.35,top=0, hp=None,fill=3,wave=.7,bump=4,puff=12,fine=1.2),
 'pattern':dict(tol=34,dark=.40,up=.30,top=0, hp=None,fill=1.5,wave=.5,bump=1.2,fine=2.),
 'leaf':   dict(tol=30,dark=.75,up=.20,top=.6,hp=.008,wave=.7,bump=2.5,fine=1.7),
 'snow':   dict(tol=17,dark=.55,up=.30,top=.4,hp=None,wave=.75,bump=5,fine=2.,pale=1.,glow=1.),
 'frost':  dict(tol=24,dark=1.,up=.30,top=.75,hp=.06,wave=.8,bump=2,fine=1.7,pale=.5,glow=.5),
 'water':  dict(tol=30,dark=.70,up=.25,top=.4,hp=None,wave=1.1,bump=3.5,cell=15,c2=6,sx=16,fine=2.,pale=.5,glow=-1),
 'light':  dict(tol=42,dark=.55,up=.15,top=.6,hp=None,wave=.5,bump=3,fine=2.,glow=.8),
 'line':   dict(tol=None,wave=.8,bump=1.,fine=1.6,pale=.35,glow=.35),
 'fur':    dict(tol=None,wave=.8,bump=1.5,fine=1.6,pale=.5,glow=.4),
 'whole':  dict(tol=None,wave=.7,bump=4,puff=12,fine=1.2,lift=1.4),
 'glass':  dict(tol=None,wave=.55,bump=1.5,fine=2.2,lift=2.3),
 'text':   dict(tol=26,dark=.60,up=.30,top=.4,hp=None,wave=.8,bump=.3,puff=2,pg=1.2,fine=1.8,pale=1.,ink=1.)}
ALIAS={'物件':'solid','花纹':'pattern','枝叶':'leaf','雪':'snow','枝上雪':'frost','水面':'water','灯光':'light','玻璃':'glass','细线':'line','毛尖':'fur','整块':'whole','大字':'text'}
LOCKED={'crop':'不裁切','size':'保持原图大小','resize':'保持原图大小','ratio':'保持原图比例','color':'只用照片原来的颜色','colour':'只用照片原来的颜色','metal':'只用照片原来的颜色','gold':'只用照片原来的颜色','filter':'不调色','background':'不换背景','text':'不加字','border':'不加边框','sticker':'不加图案'}

# ---------- 小工具 ----------
def font(n):
    try:return ImageFont.load_default(n)
    except TypeError:sys.exit('Pillow 版本太旧。运行 python3 -m pip install -U pillow 后重试。')
def gblur(z,s): # 高斯模糊，保留小数精度
    h,w=z.shape;k=max(1,int(s/3))
    a=np.asarray(Image.fromarray(z.astype(np.float32)).resize((max(2,w//k),max(2,h//k)),Image.BOX)) if k>1 else z.astype(np.float32)
    r=s/k;n=int(r*3)+1;g=np.exp(-np.arange(-n,n+1)**2/(2*r*r));g/=g.sum()
    for ax in(0,1):
        p=np.pad(a,((n,n),(0,0)) if ax==0 else ((0,0),(n,n)),'edge');a=sum(np.float32(q)*(p[i:i+a.shape[0]] if ax==0 else p[:,i:i+a.shape[1]]) for i,q in enumerate(g))
    return a if k==1 else np.asarray(Image.fromarray(a.astype(np.float32)).resize((w,h),Image.BICUBIC))
def fit(z,wh):return np.asarray(Image.fromarray(z.astype(np.float32)).resize(wh,Image.BOX if z.shape[1]>wh[0] else Image.BICUBIC)) if z.shape[::-1]!=tuple(wh) else z
def lab(a):
    a=np.where(a>.04045,((a+.055)/1.055)**2.4,a/12.92);x=a@np.float32([.4124,.3576,.1805])/.9505;y=a@np.float32([.2126,.7152,.0722]);z=a@np.float32([.0193,.1192,.9505])/1.089
    f=lambda t:np.where(t>.008856,np.cbrt(t),7.787*t+.1379);x,y,z=f(x),f(y),f(z);return np.stack([116*y-16,500*(x-y),200*(y-z)],-1).astype(np.float32)
def shape(size,items,k): # 方框 [左,上,右,下] 或一串点 → 范围
    i=Image.new('L',size)
    for q in items:ImageDraw.Draw(i).polygon([(x*k,y*k) for x,y in q],fill=255)
    return np.asarray(i,np.float32)/255
def code(ph):return zlib.crc32(np.asarray(ph)[::7,::7].tobytes())%9000+1000 # 跟着照片走，证明看过这张 grid.png

# ---------- 准备 ----------
def prep(src,d):
    if not os.path.isfile(src):sys.exit(f'找不到照片：{src}')
    os.makedirs(d,exist_ok=True);keep=os.path.join(d,'source.png')
    if src.lower().endswith(('.heic','.heif')):
        if shutil.which('sips'):subprocess.run(['sips','-s','format','png',src,'--out',keep],stdout=subprocess.DEVNULL,check=True);im=Image.open(keep)
        else:
            try:import pillow_heif;pillow_heif.register_heif_opener();im=Image.open(src)
            except ImportError:sys.exit('这是 HEIC 照片。运行 python3 -m pip install pillow-heif 后重试，或者先转成 JPG。')
    else:
        try:im=Image.open(src);im.load()
        except Exception:sys.exit(f'打不开这张照片：{src}。确认是 JPG、PNG、WebP 或 HEIC。')
    icc=im.info.get('icc_profile');im=ImageOps.exif_transpose(im)
    if im.mode=='CMYK' and icc:im,icc=srgb(im,icc),None
    elif im.mode.startswith('I') or im.mode=='F':a=np.asarray(im,np.float32);im=Image.fromarray((a/max(a.max(),1)*255).astype(np.uint8));icc=None
    elif im.mode not in('RGB','RGBA'):icc=None
    if im.mode in('RGBA','LA','PA') or 'transparency' in im.info:im=im.convert('RGBA');im=Image.alpha_composite(Image.new('RGBA',im.size,(255,255,255,255)),im) # 透明的地方垫白
    im=im.convert('RGB')
    if min(im.size)<300:sys.exit(f'照片太小了（{im.width}×{im.height}），短边至少要 300 像素，请用户换一张清楚的。')
    im.save(keep,icc_profile=icc,compress_level=1)
    ph=srgb(im,icc).copy();ph.thumbnail((1500,1500),Image.LANCZOS);ph.save(os.path.join(d,'photo.png'));g=ph.copy();q=ImageDraw.Draw(g,'RGBA');f=font(20)
    for x in range(0,ph.width,100):
        q.line([(x,0),(x,ph.height)],fill=(255,255,0,150))
        for y in range(0,ph.height,400):q.rectangle([x+1,y+1,x+46,y+24],fill=(0,0,0,160));q.text((x+3,y+1),str(x),fill=(255,255,0),font=f)
    for y in range(0,ph.height,100):
        q.line([(0,y),(ph.width,y)],fill=(0,255,255,150))
        for x in range(0,ph.width,400):q.rectangle([x+50,y+1,x+96,y+24],fill=(0,0,0,160));q.text((x+52,y+1),str(y),fill=(0,255,255),font=f)
    stamp(g,'code '+str(code(ph)));g.save(os.path.join(d,'grid.png'))
    print(f'原图 {im.width}×{im.height}，成品会保持这个大小。\n坐标按 photo.png 的 {ph.width}×{ph.height} 写：x 从 0 到 {ph.width}，y 从 0 到 {ph.height}。\n下一步：打开 photo.png 看内容，再打开 grid.png 读坐标（黄字是 x，青字是 y），右下角有一个四位的 code，写进 spot.json。')
def stamp(im,s):
    q=ImageDraw.Draw(im);f=font(34);b=q.textbbox((0,0),s,font=f);w,h=b[2]+24,b[3]+20;q.rectangle([im.width-w,im.height-h,im.width,im.height],fill=(255,40,200));q.text((im.width-w+12,im.height-h+8),s,fill=(255,255,255),font=f)
def srgb(im,icc):
    if not icc:return im
    try:return ImageCms.profileToProfile(im,ImageCms.ImageCmsProfile(io.BytesIO(icc)),ImageCms.createProfile('sRGB'),outputMode='RGB')
    except Exception:return im

# ---------- 读 spot.json，写错的地方一次说清 ----------
def load(d):
    p=os.path.join(d,'spot.json')
    if not os.path.isfile(os.path.join(d,'photo.png')):sys.exit('还没有准备照片，先运行：spot.py prep 照片 工作目录')
    if not os.path.isfile(os.path.join(d,'source.png')):sys.exit('这个工作目录是 foil.py 准备的，那是做人像用的。部位烫印要用 spot.py prep 重新准备，换一个新的工作目录，再打开新的 grid.png 读坐标。')
    if not os.path.isfile(p):sys.exit(f'还没有 {p}，先照说明写好它。')
    ph=Image.open(os.path.join(d,'photo.png')).convert('RGB');W,H=ph.size;bad=[]
    try:c=json.load(open(p,encoding='utf-8'))
    except ValueError as e:sys.exit(f'spot.json 不是合法的 JSON：{e}')
    if not isinstance(c,dict):sys.exit('spot.json 最外层要是 { }')
    def keys(o,ok,where):
        for k in o:
            if k not in ok:bad.append(f'{where}里有「{k}」，'+(f'这一项是固定的（{LOCKED[k]}），删掉它' if k in LOCKED else '没有这一项，删掉它；能写的只有 '+'、'.join(ok)))
    num=lambda v:isinstance(v,(int,float)) and not isinstance(v,bool)
    def pts(v,where,least=1):
        if isinstance(v,(list,tuple)) and len(v)==2 and all(map(num,v)):v=[v]
        if not isinstance(v,list) or not all(isinstance(q,(list,tuple)) and len(q)==2 and all(map(num,q)) for q in v):bad.append(f'{where}要写成一串点 [[x,y],[x,y]]');return []
        out=[q for q in v if not(0<=q[0]<=W and 0<=q[1]<=H)]
        if out:bad.append(f'{where}有点超出照片（宽 {W}、高 {H}）：{out[:3]}');return []
        if len(v)<least:bad.append(f'{where}至少要 {least} 个点，现在是 {len(v)} 个');return []
        return [tuple(q) for q in v]
    def area(v,where,oval=False):
        if isinstance(v,(list,tuple)) and len(v)==4 and all(map(num,v)):
            a,b,x,y=v
            if not(a<x and b<y):bad.append(f'{where}的方框要写成 [左,上,右,下]');return []
            v=[[(a+x)/2+(x-a)/2*math.cos(z*.1571),(b+y)/2+(y-b)/2*math.sin(z*.1571)] for z in range(40)] if oval else [[a,b],[x,b],[x,y],[a,y]] # 挖洞用椭圆，不留方框
        return pts(v,where,3)
    def areas(v,where,oval=False):
        if v in(None,[]):return []
        if isinstance(v,list) and (len(v)==4 and all(map(num,v)) or isinstance(v[0],list) and len(v[0])==2 and all(map(num,v[0]))):v=[v]
        if not isinstance(v,list):bad.append(f'{where}要写成一组范围，没有就写 []');return []
        return [q for i,o in enumerate(v,1) if (q:=area(o,f'{where}第 {i} 个',oval))]
    keys(c,('code','people','parts','only'),'spot.json ')
    if 'only' in c and len(str(c['only']).strip())<6:bad.append('only 是说明「为什么照片里只有这一处能烫」的，要用一句话写清楚；写不出来就删掉它，再加一处')
    if str(c.get('code'))!=str(code(ph)):bad.append('code 不对。打开 grid.png，把右下角粉色块里的四位数字抄过来。如果你看不了图片，就不要继续：这个 Skill 必须看着图做，请直接告诉用户')
    if 'people' not in c:bad.append('缺少 people：照片里每个人都圈出来（人身上不烫），没有人就写 []')
    ppl=areas(c.get('people'),'people ');parts=[]
    if not isinstance(c.get('parts'),list) or not 1<=len(c['parts'])<=6:bad.append('parts 要写 1 到 6 个部位');c['parts']=[]
    for i,o in enumerate(c['parts'],1):
        t=f'第 {i} 个部位'
        if not isinstance(o,dict):bad.append(t+'要写成 { }');continue
        t+=f'（{o.get("name","没写名字")}）';keys(o,('name','kind','where','pick','skip','cut'),t)
        k=ALIAS.get(o.get('kind'),o.get('kind'))
        if not o.get('name'):bad.append(t+'缺少 name，用几个字写清烫的是什么')
        if k not in KIND:bad.append(t+'的 kind 只能写 '+'、'.join(KIND));continue
        w=o.get('where');w=areas(w,t+'的 where ') if w else (bad.append(t+'缺少 where') or [])
        q=dict(name=str(o.get('name')),kind=k,where=w,cut=areas(o.get('cut'),t+'的 cut ',True),pick=[],skip=[])
        if KIND[k]['tol']:
            q['pick']=pts(o.get('pick') or [],t+'的 pick ',3);q['skip']=pts(o.get('skip') or [],t+'的 skip ',2)
            if w and q['pick']:
                m=shape((W+1,H+1),w,1);far=[v for v in q['pick'] if m[int(v[1]),int(v[0])]<.5]
                if far:bad.append(f'{t}的 pick 有点不在 where 里：{[list(v) for v in far]}')
        parts.append(q)
    if bad:sys.exit('spot.json 要改：\n- '+'\n- '.join(bad))
    return ph,ppl,parts,'only' in c

# ---------- 细线：胡子、灯串这种一两个像素宽的亮线，取样点点不准，直接按形状找 ----------
def thread(lum,zone,u):
    """某个方向上连成一条、而且两边都比它暗的地方才算。绒毛边缘只有一边暗，毛的纹理连不长，都会被排除"""
    ys,xs=np.nonzero(zone>.5);out=np.zeros_like(lum)
    if not len(ys):return out
    g=int(26*u)+4;y0,y1,x0,x1=max(0,ys.min()-g),ys.max()+g,max(0,xs.min()-g),xs.max()+g;L=gblur(lum[y0:y1,x0:x1],max(.6,.7*u));P=np.pad(L,g+8,'edge');h,w=L.shape;q=g+8
    at=lambda dx,dy:P[q+int(round(dy)):q+int(round(dy))+h,q+int(round(dx)):q+int(round(dx))+w];best=np.zeros_like(L);n=9
    for i in range(18):
        a=math.pi*i/18;c,s=math.cos(a),math.sin(a);T=[t*11*u/(n//2) for t in range(-(n//2),n//2+1)];mid=np.stack([at(t*c,t*s) for t in T])
        for d in(3.2*u,5.5*u):
            d=max(2,d);l=np.stack([at(t*c-d*s,t*s+d*c) for t in T]);r=np.stack([at(t*c+d*s,t*s-d*c) for t in T]);e=np.minimum(mid-l,mid-r);best=np.maximum(best,np.minimum(e.mean(0),np.sort(e,0)[2]*2.2))
    m=np.clip((best-.030)/.035,0,1);P=np.pad(m,g+8);far=np.zeros_like(m) # 连不到 40 像素长的碎线不要
    for i in range(24):
        a=math.pi*i/24;c,s=math.cos(a),math.sin(a);far=np.maximum(far,np.mean([np.maximum.reduce([at(t*c-e*s,t*s+e*c) for e in(-1.5*u,0,1.5*u)]) for t in np.linspace(-min(20*u,g+4),min(20*u,g+4),11)],0))
    m=m*np.clip((far-.50)/.18,0,1);m=np.asarray(Image.fromarray((m*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)),np.float32)/255;out[y0:y1,x0:x1]=gblur(m,.5);return out

def snapped(t,where,zone,k,u):
    """同一条框边上，里外都有线、被框齐齐切断的位置。只看 where 的边，cut 挖掉的地方不算"""
    h,w=t.shape;box=shape((w,h),where,k);best=[]
    for poly in where:
        c=np.mean(poly,0)
        for a,b in zip(poly,list(poly[1:])+list(poly[:1])):
            a,b=np.array(a,float)*k,np.array(b,float)*k;L=float(np.hypot(*(b-a)))
            if L<60*u:continue
            n=int(L);v=(b-a)/L;nm=np.array([-v[1],v[0]]);p=a+np.linspace(0,1,n)[:,None]*(b-a);hit=[]
            for side in(1,-1):
                q=np.round(p+nm*side*4*u).astype(int);ok=(q[:,0]>=0)&(q[:,0]<w)&(q[:,1]>=0)&(q[:,1]<h);x,y=q[:,0].clip(0,w-1),q[:,1].clip(0,h-1);hit.append((ok,t[y,x]>.35,box[y,x]>.5,zone[y,x]>.5))
            A,B=hit;grow=lambda z:np.convolve(z,np.ones(2*int(4*u)+1),'same')>0 # 斜着穿过去的线，里外会错开一点
            cross=(A[0]&B[0])&grow(A[1])&grow(B[1])&(A[2]!=B[2])&(A[3]|B[3]);e=np.flatnonzero(np.diff(np.r_[0,cross.astype(int),0]));got=[p[(i+j)//2]/k for i,j in zip(e[::2],e[1::2]) if j-i>=2]
            if len(got)>len(best):best=got
    return [[int(round(x)),int(round(y))] for x,y in best]

# ---------- 毛尖：猫狗身上迎光的一根根毛。整片烫像锡纸，只烫亮的毛尖像银丝 ----------
def strands(lum,zone,u):
    """比周围亮的细毛。门槛跟着周围的起伏走，白猫和黑狗都能用"""
    d=gblur(lum,.8*u)-gblur(lum,7*u);s=np.sqrt(np.maximum(gblur(d*d,30*u),1e-6));m=np.clip(d/np.maximum(s,.015)*2-1.2,0,1)*np.clip(d/.0075-1.2,0,1);return m*zone*gblur(zone,14*u) # 边缘慢慢淡出，不留框线

# ---------- 圈范围：用取样点学颜色 ----------
def select(raw,ppl,parts,k):
    """raw 是工作尺寸的照片，k 是 photo.png 坐标到工作尺寸的倍数。返回总范围、每个部位的范围和取样点命中情况"""
    h,w=raw.shape[:2];sz=(w,h);u=max(w,h)/1500;im8=Image.fromarray((raw*255+.5).astype(np.uint8));med=np.asarray(im8.filter(ImageFilter.MedianFilter(5)),np.float32)/255;La,Lm=lab(raw),lab(med);lum=raw@LUM
    man=shape(sz,ppl,k) if ppl else np.zeros((h,w),np.float32)
    if ppl:man=np.asarray(Image.fromarray((man*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)),np.float32)/255
    out=[]
    for q in parts:
        K=KIND[q['kind']];zone=shape(sz,q['where'],k)*(1-(shape(sz,q['cut'],k) if q['cut'] else 0))*(1-man);m=zone;cutoff=0.;snap=[];hit=[];same=[];odd=[]
        if K['tol']:
            A=Lm if K.get('fill') else La
            def swatch(pt,top,no=None): # 一个点附近的代表色。先扔掉和 skip 一样的颜色，点偏一点也没关系；几乎全是 skip 的颜色就算点错了
                x,y=pt[0]*k,pt[1]*k;r=max(3,int(7*u));a=A[max(0,int(y-r)):int(y+r)+1,max(0,int(x-r)):int(x+r)+1].reshape(-1,3)
                if no is not None:
                    e=np.min([np.sqrt(((a-c)[:,0]*.8)**2+(a-c)[:,1]**2+(a-c)[:,2]**2) for c in no],0);n=e>K['tol']*.28
                    if n.mean()<.12:return None
                    a=a[n]
                a=a[a[:,0]>=np.quantile(a[:,0],top)];return np.median(a,0)
            def dist(P):
                best=np.full((h,w),1e9,np.float32)
                for c in P:
                    e=A-c;l=e[...,0];l=np.where(l<0,l*K['dark'],l*K['up']);best=np.minimum(best,l*l+e[...,1]**2+e[...,2]**2)
                return np.sqrt(best)
            off=[swatch(p,0) for p in q['skip']];on=[swatch(p,K['top'],off) for p in q['pick']];far=lambda c,o:float(np.hypot((c-o)[0]*.5,np.hypot(*(c-o)[1:])))
            for i,c in enumerate(on): # 和别的取样点不像，反而更像 skip：也是点错了
                rest=[far(c,o) for j,o in enumerate(on) if c is not None and o is not None and j!=i]
                if rest and min(rest)>25 and min(far(c,o) for o in off)<min(rest)*.6:on[i]=None
            same=[0 if c is not None else 1+min(range(len(off)),key=lambda j:far(swatch(p,K['top']),off[j])) for c,p in zip(on,q['pick'])];good=[c for c in on if c is not None] or [swatch(p,K['top']) for p in q['pick']];dp,ds=dist(good),dist(off)
            odd=[] if len(good)<3 else [i for i,c in enumerate(on) if c is not None and sorted(float(np.hypot(*(c-o)[1:])) for o in good)[1]>28]
            m=np.clip((K['tol']-dp)/(K['tol']*.35)+.5,0,1)*np.clip((ds-dp)/6+.5,0,1)
            if K['hp'] is not None:m=m*np.clip((lum-gblur(lum,28*u)-K['hp'])/.05+.5,0,1)
            if K.get('fill'):m=np.clip((gblur(m,K['fill']*u)-.42)/.25+.5,0,1)
            ring=np.asarray(Image.fromarray((zone*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9)),np.float32)/255-np.asarray(Image.fromarray((zone*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)),np.float32)/255;ring=(ring>.5)&(man<.5);cutoff=float((m[ring]>.6).mean()) if ring.any() else 0. # 边界外面还是同样的颜色＝被硬切断
            if cutoff:m=m*(1-_ss(0,.10,gblur((ring&(m>.6)).astype(np.float32),10*u))) # 硬切的地方慢慢淡出，不留直线
            m=m*zone
            near=lambda p,r:m[max(0,int(p[1]*k-r)):int(p[1]*k+r)+1,max(0,int(p[0]*k-r)):int(p[0]*k+r)+1];hit=[not z and float(near(p,9*u).max())>.5 for p,z in zip(q['pick'],same)];leak=[float(near(p,4*u).mean())>.5 for p in q['skip']]
        else:
            leak=[]
            if q['kind']=='line':m=thread(lum,zone,u);snap=snapped(m,q['where'],zone,k,u);m=m*zone
            if q['kind']=='fur':m=strands(lum,zone,u)
        out.append(dict(part=float(m.sum()/max(1,zone.sum())),tight=any(len(w)>4 for w in q['where']),m=m,hit=hit,same=same,odd=odd,leak=leak,cut=cutoff,snap=snap))
    return man,out
def relief(raw,parts,sel):
    """每一小块箔的朝向，决定转到哪个角度会亮"""
    h,w=raw.shape[:2];s=1250/math.sqrt(w*h);W,H=round(w*s),round(h*s);L=fit(raw@LUM,(W,H));nx=np.zeros((H,W),np.float32);ny=nx.copy();P={n:nx.copy() for n in('fine','glow','lift','pale','ink')};P['fine']+=1.6;P['lift']+=1;rg=np.random.default_rng(12)
    def low(cell,sx):return np.asarray(Image.fromarray(rg.normal(0,1,(int(H/cell)+3,int(W/(cell*sx))+3)).astype(np.float32)).resize((W,H),Image.BICUBIC))
    for q,r in zip(parts,sel):
        K=KIND[q['kind']];m=fit(r['m'],(W,H));o=m>.003;sx=K.get('sx',1);wv=K['wave'];u,v=[low(K.get('cell',170),sx)*.5*wv+low(K.get('c2',60),sx)*.28*wv for _ in(0,1)]
        for z,g in((3.,K['bump']),(9.,K['bump']*1.3)):y,x=np.gradient(gblur(L,z));u=u-np.clip(x*z*g,-.7,.7);v=v+np.clip(y*z*g,-.7,.7)
        if K.get('puff'):p=K['puff'];y,x=np.gradient(np.sqrt(np.clip(gblur(m,p)*.5+gblur(m,p/2.5)*.5,0,1)));g=p*K.get('pg',2.4);u=u-np.clip(x*g,-1.2,1.2);v=v+np.clip(y*g,-1.2,1.2)
        nx=np.where(o,u,nx);ny=np.where(o,v,ny)
        for n,z in(('fine',1.6),('glow',0),('lift',1),('pale',0),('ink',0)):P[n]=np.where(o,np.float32(K.get(n,z)),P[n])
    f=fit(np.maximum.reduce([r['m'] for r in sel]),(W,H));b=gblur(f,1.1)*1.4;gy,gx=np.gradient(b);P.update(nx=np.clip(nx,-1.5,1.5)*.17-gx*1.3*.07,ny=np.clip(ny,-1.5,1.5)*.17+gy*1.3*.07);return P

# ---------- 金属：保持照片原色，一片光扫过去 ----------
class Gild:
    """一批像素（照片色 c、位置、朝向）在任意角度下的颜色"""
    def __init__(s,c,x,y,W,H,P):
        s.c=c;card=W/H;u=(x+.5)/W;v=1-(y+.5)/H;X=(u*card).astype(np.float32);Y=v.astype(np.float32);s.px,s.py=(u*2-1).astype(np.float32)*card,(v*2-1).astype(np.float32)
        pw,ph=P['nx'].shape[::-1];i=np.minimum((u*pw).astype(int),pw-1);j=np.minimum(((1-v)*ph).astype(int),ph-1);g=lambda n:P[n][j,i]
        fx=np.clip(u*pw-.5,0,pw-1.001);fy=np.clip((1-v)*ph-.5,0,ph-1.001);a0,b0=fx.astype(int),fy.astype(int);fx=(fx-a0).astype(np.float32);fy=(fy-b0).astype(np.float32)
        lin=lambda z:(z[b0,a0]*(1-fx)+z[b0,a0+1]*fx)*(1-fy)+(z[b0+1,a0]*(1-fx)+z[b0+1,a0+1]*fx)*fy
        Q=g('fine');rnd=lambda t:_h2(np.floor(X*720*Q)+t,np.floor(Y*720*Q)+t)-.5;a,b=rnd(0),rnd(37);e=_n(X*420*Q,Y*420*Q)-.5;t=_n(X*14,Y*14)*3;cr=_ss(.82,.97,_n(X*26+t,Y*90+t))
        n1=(_n(X*2.6,Y*2.6)-.5)*.09+(_n(X*9,Y*9)-.5)*.03+lin(P['nx'])+(a+e*.8)*.052+cr*.02;n2=(_n(X*2.6+9,Y*2.6+9)-.5)*.09+(_n(X*9+5,Y*9+5)-.5)*.03+lin(P['ny'])+(b-e*.6)*.052-cr*.04
        N=np.stack([n1,n2,np.ones_like(n1)],1);s.N=(N/np.linalg.norm(N,axis=1,keepdims=True)).astype(np.float32);s.g=1+a*.12
        lu=c@LUM;mx,mn=c.max(1),c.min(1);sa=(mx-mn)/np.maximum(mx,.01);w0=np.maximum(_ss(.38,.62,lu),g('pale'));k=_ss(.30,.55,sa);y=g('glow');w=(w0+(np.where(y<0,w0,y)-w0)*k)[:,None] # 浅色和灯光不压暗，不然雪变铁灰、黄变橄榄绿
        z=c*np.minimum(1,(.60+.26*w)/np.maximum(lu,.01)[:,None]);bl=(z@LUM)[:,None];z=bl+(z-bl)*1.15;up=np.clip(.17/np.maximum(bl,.01),1,g('lift')[:,None]);q=z+(bl+(z-bl)*.45-z)*np.clip((up-1)*2,0,1);q=q*up
        white=(.45*_ss(.10,.34,lu)*(1-w[:,0]*_ss(.08,.30,sa)*.75))[:,None];keep=q*np.minimum(1.45,1/np.maximum(q.max(1),.01))[:,None];a2=np.minimum(q*1.45,1);a3=np.minimum(q*1.75,1);a3=a3+(1-a3)*white
        k3=keep+(1-keep)*.45*(1-_ss(.08,.30,sa)*.6)[:,None];s.k=[v.astype(np.float32) for v in(z*(.42+.34*w),z*(.92+.05*w),a2+(keep-a2)*w,a3+(k3-a3)*w)]
        d=(g('ink')*(1-_ss(.10,.26,lu)))[:,None] # 黑字原色烫了看不见，迎光时泛一层银灰
        if d.any():s.k[2]=s.k[2]+(.26-s.k[2])*d;s.k[3]=s.k[3]+(.62-s.k[3])*d
    def light(s,x,y):
        R=_rot(x,y);N=s.N@R.T;E=-(np.outer(s.px,R[:,0])+np.outer(s.py,R[:,1]));E[:,2]+=D;E/=np.linalg.norm(E,axis=1,keepdims=True);r=2*(E*N).sum(1)[:,None]*N-E;rx=.90*r[:,0]-.44*r[:,1];ry=.44*r[:,0]+.90*r[:,1];L=.30+.12*_ss(-.6,.6,ry)
        for k,cx,cy,sx,sy,e in((-.24,.12,.05,.06,.8,.12),(.92,-.15,.08,.11,.55,.13),(.74,.42,-.05,.11,.6,.13),(.56,-.62,0,.12,.7,.13)):L=L+k*(1-_ss(-e,e,np.abs(rx-cx)-sx))*(1-_ss(-e,e,np.abs(ry-cy)-sy))
        return np.maximum(L*s.g,0)
    def color(s,x,y):
        L=s.light(x,y)[:,None];a,b,c,d=s.k;m=lambda p,q,t:p+(q-p)*t
        return np.clip(np.where(L<.10,m(a*.85,a,L/.1),np.where(L<.36,m(a,b,(L-.10)/.26),np.where(L<.74,m(b,c,(L-.36)/.38),m(c,d,np.minimum((L-.74)/.3,1))))),0,1)
def _h2(x,y):
    x=np.mod(x*np.float32(123.34),1);y=np.mod(y*np.float32(456.21),1);d=x*(x+np.float32(45.32))+y*(y+np.float32(45.32));return np.mod((x+d)*(y+d),1)
def flat(im8,f,P,ang,out=None):
    """正面、原尺寸。没烫的像素原样不动"""
    H,W=f.shape;out=im8.copy();ys,xs=np.nonzero(f>.003);n=1_000_000
    for i in range(0,len(ys),n):
        y,x=ys[i:i+n],xs[i:i+n];c=im8[y,x].astype(np.float32)/255;m=f[y,x][:,None];out[y,x]=((c*(1-m)+Gild(c,x,y,W,H,P).color(*ang)*m)*255+.5).astype(np.uint8)
    return out
class SpotShine(Shine): # 动起来的整张照片：没烫的地方就是原照片，不加纸纹、不变亮暗
    def __init__(s,a8,f,P):
        z=np.zeros_like(f);Shine.__init__(s,a8,f,z,z,'spot');s.photo=np.asarray(a8,np.float32)/255;y,x=np.nonzero(s.o);s.g=Gild(s.c,x,y,s.W,s.H,P)
    def face(s,x,y,light=None):
        col=s.photo.copy();col[s.o]=col[s.o]*(1-s.f)+s.g.color(x,y)*s.f;return np.clip(col,0,1)

# ---------- 圈好以后先自查 ----------
def build(d):
    ph,ppl,parts,only=load(d);src=Image.open(os.path.join(d,'source.png'));icc=src.info.get('icc_profile');src=src.convert('RGB');s=min(1,2000/max(src.size));wk=(round(src.width*s),round(src.height*s));raw=np.asarray(srgb(src,icc).resize(wk,Image.LANCZOS) if s<1 else srgb(src,icc),np.float32)/255
    man,sel=select(raw,ppl,parts,wk[0]/ph.width);P=relief(raw,parts,sel);f=np.maximum.reduce([r['m'] for r in sel]);bad=[];note=[]
    for q,r in zip(parts,sel):
        t=f"「{q['name']}」";pc=r['m'].mean()*100;note.append(f'{t}占画面 {pc:.1f}%');miss=[list(p) for p,o in zip(q['pick'],r['hit']) if not o];lk=[list(p) for p,o in zip(q['skip'],r['leak']) if o]
        if q['kind'] in('solid','pattern','leaf','frost') and re.search('(?<!羽)毛(?![绒衣线毯巾笔呢玻])|[猫狗]|爪|额头',q['name']) and not re.search('龙|玩偶|公仔|挂件|雕|灯|项圈|铃|围巾|帽|衣|牌|领结|绳|碗|窝',q['name']):bad.append(t+'是在整片烫真动物的毛，会像贴了一块锡纸。改烫胡子：kind 写 line，where 框住整个头和胡子，cut 挖掉嘴和鼻子；胡子不明显时，再加一个 kind 是 fur 的部位，只烫迎光的毛尖。如果其实是玩偶或衣物，在 name 里写明')
        if q['kind']=='line' and pc<.05:bad.append(t+'没有找到细的亮线。把 where 放大，或者这里没有适合烫的细线，换一个部位');continue
        k=wk[0]/ph.width;u=max(wk)/1500;rest=[o['m'] for o in sel if o is not r];lit=lambda x,y:any(float(m[max(0,int(y*k-6*u)):int(y*k+6*u)+1,max(0,int(x*k-6*u)):int(x*k+6*u)+1].max())>.5 for m in rest) # 断口外面有别的部位接着烫，看不出断
        sn=[p for p in r['snap'] if not lit(*p)]
        if len(sn)>3:
            s=f"{t}有 {len(sn)} 根线在 where 的同一条边上被齐齐切断：{sn[:6]}{' 等' if len(sn)>6 else ''}"
            if len(sn)>5:bad.append(s+'，成品上会看到一条假的直线。把 where 往那一边放大，让每根毛自己收尾，可以一直放到照片边上；放大后碰到眼睛、嘴、围巾这些不该烫的，用 cut 挖掉')
            else:note.append('注意：'+s+'。如果是胡子的根部就没关系，不是的话把 where 往那一边放大')
        if q['kind']=='solid' and pc>.5 and r['part']<.62 and r['tight']:note.append(f"注意：{t}只烫到了圈出来的 {r['part']*100:.0f}%。如果漏掉的是它的暗面，把暗面也点进 pick；是高楼高塔就改用 glass，整座一起烫")
        if pc<.05:bad.append(t+'几乎没圈上。检查 pick 是不是点在了要烫的东西上，或者 skip 点到了颜色一样的地方')
        if any(r['same']):bad.append(f"{t}有 pick 点和 skip 点颜色一样，分不开："+'；'.join(f'pick {list(p)} 像 skip {list(q["skip"][o-1])}' for p,o in zip(q['pick'],r['same']) if o)+'。对着 grid.png 看这几对，哪个点偏了就挪哪个。两个都没点偏，说明东西和背景颜色太像：把 kind 改成 whole，沿着它的轮廓点一圈，不靠颜色')
        elif pc>=.05 and len(miss)>len(r['hit'])*.34:bad.append(f'{t}有 {len(miss)} 个 pick 点没烫上：{miss}。多半是和 skip 的颜色太像，或者点在了暗处，把点挪到受光的地方')
        if lk:bad.append(f'{t}漏到了不该烫的地方：{lk}。把 where 收紧，或用 cut 挖掉那一块')
        if r['odd']:note.append(f"注意：{t}这些 pick 点的颜色和其他点差得远：{[list(q['pick'][i]) for i in r['odd']]}，确认是不是点到了旁边的东西")
        if r['cut']>.12:
            s=f"{t}有 {r['cut']*100:.0f}% 的边界是硬切的：边界外面还是同样的颜色，成品上会有一条生硬的直线"
            if r['cut']>.42 and q['kind'] in('solid','text'):bad.append(s+'。先看 check-范围.png：如果背景也变粉了，就在背景上加 skip 点，或者换一个和背景颜色差得远的部位；如果是东西没圈完，就把 where 放大，把它整个包进去；如果旁边本来就是同样颜色的东西（白枕头挨着白床单），把 kind 改成 whole，沿着轮廓点一圈')
            elif q['kind'] in('solid','text','pattern','light') or r['cut']>.4:note.append('注意：'+s+'，看检查图明不明显')
    c=f.mean()*100
    if c>35:bad.append(f'一共烫了画面的 {c:.0f}%，太多了，整张都在闪就没有重点。只留最亮、最好看的一两处')
    hair=all(q['kind'] in('line','fur') for q in parts)
    if hair and c<1.2:bad.append(f'胡子和毛一共只有画面的 {c:.1f}%，放在手机上几乎看不出来。'+('把 fur 的 where 放大到身上迎光的地方' if any(q['kind']=='fur' for q in parts) else '再加一个部位：kind 写 fur，where 沿着头和身体迎光的地方点一圈，cut 挖掉脸，只会烫亮的毛尖')+'。旁边有项圈、玩具、花纹垫子，也可以一起烫')
    if .6<=c<5 and len(parts)==1 and not hair and not only:bad.append(f'只烫了一处，才占画面的 {c:.1f}%，会显得没做完。留着它，再加一处：从它周围挑最亮的，比如受光的树、灯、水面、雪、楼顶、花纹。仔细看过，照片里确实没有第二处能烫，才在最外层加一项 "only":"一句话说明原因"')
    if c<.6 and not hair:bad.append(f'一共只烫了画面的 {c:.1f}%，几乎看不出来。换面积大一点、更亮的部位')
    ys,xs=np.nonzero(f>.3)
    if not len(ys):sys.exit('没有圈到任何东西，要改：\n- '+'\n- '.join(bad))
    i=np.random.default_rng(1).permutation(len(ys))[:40000];g=Gild(raw[ys[i],xs[i]],xs[i],ys[i],wk[0],wk[1],P);best=[]
    for x in range(-14,15,4):
        for y in(-6,-2,2,6):v=g.color(x,y)@LUM;best.append((-abs(float((g.light(x,y)>.74).mean())-.30)+float(v.std())*.5,(x,y),v))
    best.sort(key=lambda z:-z[0]);ang=best[0][1];other=max(best,key=lambda z:float(np.abs(z[2]-best[0][2]).mean()));move=float(np.abs(other[2]-best[0][2]).mean())
    if move<.045:bad.append('转动时几乎看不出反光变化。多半是选的地方太暗，换受光的部位。换过两次还是这样，说明这张照片不适合，直接告诉用户，请他换一张')
    return dict(ph=ph,src=src,icc=icc,raw=raw,f=f,man=man,P=P,parts=parts,sel=sel,bad=bad,note=note,ang=ang,ang2=other[1],move=move,cover=c)
def digest(d):return zlib.crc32(open(os.path.join(d,'spot.json'),'rb').read()+b'v1')
def draft(d):
    b=build(d);k=digest(d)%9000+1000;raw,f=b['raw'],b['f'];H,W=f.shape;a8=(raw*255+.5).astype(np.uint8);r=Image.fromarray((raw*255*(.55*(1-f[...,None]))+np.float32([255,40,200])*f[...,None]).astype(np.uint8));s=W/b['ph'].width;q=ImageDraw.Draw(r);e=max(7,W/130)
    for p,t in zip(b['parts'],b['sel']):
        for w in p['where']:q.line([(x*s,y*s) for x,y in w+w[:1]],fill=(255,255,255),width=2)
        for pts,ok,col in((p['pick'],t['hit'],(60,255,90)),(p['skip'],[not v for v in t['leak']],(70,170,255))):
            for (x,y),o in zip(pts,ok):x,y=x*s,y*s;q.ellipse([x-e,y-e,x+e,y+e],fill=col if o else (255,30,30),outline=(0,0,0),width=2)
    r.thumbnail((1500,1500));stamp(r,'A '+str(k)[:2]);r.save(os.path.join(d,'check-范围.png'))
    A=[a8,flat(a8,f,b['P'],b['ang']),flat(a8,f,b['P'],b['ang2'])];n=int(min(W,H)*.42);g=fit(gblur(f,n/4),(W//8,H//8));j=np.unravel_index(np.argmax(g),g.shape);x0=int(min(max(j[1]*8-n//2,0),W-n));y0=int(min(max(j[0]*8-n//2,0),H-n)) # 放大最值得看的一块
    cw=620;h1=round(cw*H/W);o=Image.new('RGB',(cw*3+20,h1+cw+10),(33,31,30))
    for i,v in enumerate(A):v=Image.fromarray(v);o.paste(v.resize((cw,h1),Image.LANCZOS),(i*(cw+10),0));o.paste(v.crop((x0,y0,x0+n,y0+n)).resize((cw,cw),Image.LANCZOS),(i*(cw+10),h1+10))
    stamp(o,'B '+str(k)[2:]);o.save(os.path.join(d,'check-效果.png'));print('；'.join(b['note'])+f"。总共 {b['cover']:.1f}%。")
    if b['bad']:sys.exit('还不能出成品，要改 spot.json：\n- '+'\n- '.join(b['bad'])+'\n改好再运行一次 draft。check-范围.png 里粉色是会烫的地方，红点是没圈对的点。')
    print('自动检查通过，但好不好看要你来判断。打开这两张图：\n1. check-范围.png：粉色是会烫的地方。有没有漏到天空、背景、人身上？有没有该烫的断掉？\n2. check-效果.png：左边是原图，中间和右边是两个角度。金属感明显吗？原来的花纹和颜色还在吗？\n有问题就改 spot.json 再 draft。满意了，把两张图右下角 A 和 B 后面的数字连起来当核对码，运行：spot.py make 工作目录 核对码')
def make(d,given):
    fmt=load_fmt(d)
    b=build(d)
    if b['bad']:sys.exit('还不能出成品，先运行 draft 按提示修改：\n- '+'\n- '.join(b['bad']))
    if not os.path.isfile(os.path.join(d,'check-效果.png')):sys.exit('先运行 draft，看过检查图再出成品。')
    if given!=str(digest(d)%9000+1000):sys.exit('核对码不对。spot.json 改过以后要重新 draft；打开 check-范围.png 和 check-效果.png，把右下角 A、B 后面的数字连起来（一共四位）。')
    src=np.asarray(b['src']);H,W=src.shape[:2];f=np.clip(fit(b['f'],(W,H)),0,1);f[fit(b['man'],(W,H))>.02]=0;im=flat(src,f,b['P'],b['ang']);same=bool((im[f<=.003]==src[f<=.003]).all())
    if im.shape!=src.shape or not same:sys.exit('自检没通过：成品和原图的大小或没烫的地方对不上，请把这句话告诉用户。')
    out=os.path.join(d,'成品');os.makedirs(out,exist_ok=True);Image.fromarray(im).save(os.path.join(out,'烫印.png'),icc_profile=b['icc'])
    s=min(1,1440/max(b['raw'].shape));h,w=b['raw'].shape[:2];w,h=round(w*s),round(h*s);a=np.asarray(Image.fromarray((b['raw']*255+.5).astype(np.uint8)).resize((w,h),Image.LANCZOS));g=SpotShine(a,np.clip(fit(b['f'],(w,h)),0,1),b['P']);cw,ch=(1080,round(1080*h/w/2)*2) if w<=h else (round(1080*w/h/2)*2,1080);ok=live(g,out,'烫印',cw,ch,fmt,b['ang'],Image.fromarray(np.asarray(srgb(Image.fromarray(im),b['icc']))))
    print(f'成品在 {out}\n- 烫印.png：{W}×{H}，和原图一样大，没裁切，没烫的地方和原图一模一样\n'+('\n'.join((['- 烫印-iPhone实况.pvt：从 Mac 隔空投送到 iPhone 就是实况图；别拆开、别改名'] if fmt!='B' else [])+(['- 烫印-安卓视频.mp4：普通视频，安卓用'] if fmt!='A' else [])) if ok else '- 会动的版本没有出：缺少 ffmpeg。运行 python3 -m pip install imageio-ffmpeg，再 make 一次')+'\n只把「成品」里的文件给用户，check 和 grid 开头的图不要发。')
if __name__=='__main__':
    a=sys.argv[1:]
    if len(a)==4 and a[0]=='prep' and is_fmt(a[3]):prep(a[1],a[2]);save_fmt(a[2],a[3])
    elif len(a) in(3,4) and a[0]=='prep':sys.exit('还没选格式。'+ASK+'，比如：spot.py prep 照片 工作目录 A。')
    elif len(a)==2 and a[0]=='draft':draft(a[1])
    elif len(a) in(3,4) and a[0]=='make' and (len(a)==3 or is_fmt(a[3])):
        if len(a)==4:save_fmt(a[1],a[3])
        make(a[1],a[2].replace(' ',''))
    elif len(a)==2 and a[0]=='make':sys.exit('make 后面要加核对码：先运行 draft，看过两张检查图，把右下角 A、B 后面的数字连起来。')
    else:sys.exit(__doc__)
