#!/usr/bin/env python3
# 作者 xiaoma，© 2026 保留所有权利。个人免费使用，不可商用，条款见 LICENSE.txt
"""把照片做成烫金卡。
  foil.py prep 照片 工作目录 格式     转正、缩放，画出带坐标的网格图。格式由用户选：A iPhone 实况图、B 安卓视频、C 都要（都带静态图）
  foil.py outline 工作目录            把 card.json 里圈的位置画出来，供核对
  foil.py draft 工作目录 [编号]        出检查图和 选风格.png，几秒一张，用来反复调
  foil.py make 工作目录 编号           出成品：静态图，加上用户选的格式。编号由用户选：1 涂鸦红、2 涂鸦蓝、3 撕箔边。临时换格式，就在最后加上字母
"""
import sys,os,json,zlib,math,colorsys,subprocess,shutil
try:
    import numpy as np
    from PIL import Image,ImageDraw,ImageFilter,ImageFont,ImageOps
except ImportError:
    sys.exit('缺少 numpy 或 Pillow。装好再运行：python3 -m pip install numpy pillow（建议装在虚拟环境里）')
HERE=os.path.dirname(os.path.abspath(__file__));W=1040;H=1300;yy=xx=None
PICK={'1':('涂鸦红','doodle','red'),'2':('涂鸦蓝','doodle','blue'),'3':('撕箔边','foil',None)};MENU='1 红色涂鸦、2 蓝色涂鸦、3 金箔撕边'

from shine import Shine,STILL,live,ffmpeg,ASK,is_fmt,save_fmt,load_fmt

# ---------- 基础 ----------
def size(h):
    global H,yy,xx;H=int(h);yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
def noise(rg,cell):return np.asarray(Image.fromarray(rg.normal(0,1,(int(H/cell)+4,int(W/cell)+4)).astype(np.float32)).resize((W,H),Image.BICUBIC))
def fbm(rg,cell,o=5):
    z=0;a=1
    for _ in range(o):z=z+a*noise(rg,max(1.5,cell));cell/=2.1;a*=.55
    return z
def blur(m,r):return np.asarray(Image.fromarray((np.clip(m,0,1)*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)),np.float32)/255
def polar(x,y,f,a=0,n=120):
    t=np.linspace(0,2*np.pi,n,endpoint=False);r=f(t);return [(x+r[i]*np.cos(t[i]+a),y+r[i]*np.sin(t[i]+a)) for i in range(n)]
def heart(x,y,r,a=0,n=90):
    t=np.linspace(0,2*np.pi,n,endpoint=False);u=16*np.sin(t)**3/17*r;v=-(13*np.cos(t)-5*np.cos(2*t)-2*np.cos(3*t)-np.cos(4*t))/17*r
    return [(x+u[i]*np.cos(a)-v[i]*np.sin(a),y+u[i]*np.sin(a)+v[i]*np.cos(a)) for i in range(n)]
flower=lambda x,y,r,a=0,k=5:polar(x,y,lambda t:r*(.62+.38*np.abs(np.cos(k*t/2))**.7),a)

class Card:
    """art 是印刷色，f 是箔的位置，nx/ny 是每一小块箔的朝向（决定它什么时候亮）。"""
    def __init__(s,photo,cfg,crop,box,bg,rad=0):
        x0,y0,x1,y1=box;a,b,c,d=crop;ph=photo.crop(crop).resize((x1-x0,y1-y0),Image.LANCZOS);s.cfg=cfg
        s.k=(x1-x0)/(c-a);s.map=lambda x,y:((x-a)*s.k+x0,(y-b)*s.k+y0)
        i=Image.new('L',(W*2,H*2));ImageDraw.Draw(i).rounded_rectangle([v*2 for v in box],rad*2,fill=255);i=i.resize((W,H),Image.BOX)
        g=np.full((H,W,3),bg,np.float32)+(noise(np.random.default_rng(3),2)*1.6)[...,None];z=Image.new('RGB',(W,H));z.paste(ph,(x0,y0))
        s.art=Image.composite(z,Image.fromarray(np.clip(g,0,255).astype(np.uint8)),i)
        s.f=np.zeros((H,W),np.float32);s.nx=s.f.copy();s.ny=s.f.copy();s.col=np.zeros((H,W,3),np.float32)
        s.people=[s.poly(p['outline']) for p in cfg['subjects']]+[s.poly(polar(x,y,lambda t:0*t+q*1.1)) for x,y,q in cfg['sun']];s.person=np.maximum.reduce([s.f*0]+s.people);s.avoid=np.maximum.reduce([s.f*0]+[s.poly(p) for p in cfg.get('avoid',[])])
    def poly(s,p):
        i=Image.new('L',(W,H));ImageDraw.Draw(i).polygon([s.map(*v) for v in p],fill=255);return np.asarray(i,np.float32)/255
    def put(s,m,u,v,metal,rg,crinkle=.12):
        o=m>.003;cu,cv=fbm(rg,38,4)*crinkle,fbm(rg,38,4)*crinkle
        s.nx[o]=(u+cu)[o];s.ny[o]=(v+cv)[o];s.col[o]=np.array(metal,np.float32);s.f=np.maximum(s.f,m)
    def lines(s,ls,metal,rg,crinkle):
        q=3;big=Image.new('L',(W*q,H*q));n1=Image.new('F',(W,H));n2=Image.new('F',(W,H));bd,a,b=ImageDraw.Draw(big),ImageDraw.Draw(n1),ImageDraw.Draw(n2)
        for p,w,u,v in ls:
            bd.line([(x*q,y*q) for x,y in p],fill=255,width=max(1,round(w*q)),joint='curve');a.line(p,fill=float(u),width=round(w)+2);b.line(p,fill=float(v),width=round(w)+2)
        s.put(np.asarray(big.resize((W,H),Image.BOX),np.float32)/255,np.asarray(n1),np.asarray(n2),metal,rg,crinkle)
    def shadow(s,r,dy,a):
        sh=np.roll(blur(s.f,r),dy,0);sh[:dy]=0;sh=sh[...,None]*a;s.art=Image.fromarray((np.asarray(s.art,np.float32)*(1-sh)).astype(np.uint8))
    def cover(s,shape,rg,metal): # 盖住车牌、号码这类东西：一块实心的箔
        for x,y,q in s.cfg['cover']:
            x,y=s.map(x,y);i=Image.new('L',(W*2,H*2));ImageDraw.Draw(i).polygon([(a*2,b*2) for a,b in shape(x,y,q*s.k)],fill=255);m=np.asarray(i.resize((W,H),Image.BOX),np.float32)/255;s.put(m,noise(rg,40)*.5,noise(rg,40)*.5,metal,rg,.16)
    def shine(s,style):
        A=np.asarray(s.art,np.float32);m=s.f[...,None];o=blur(s.f,1.2)[...,None]>.02;A=np.where(o&(m>.0),A*(1-m)+s.col*m,A)
        return Shine(A,s.f,np.clip(s.nx,-1.5,1.5),np.clip(s.ny,-1.5,1.5),style)
    def on_faces(s):
        n=[]
        for p in s.cfg['subjects']:
            if 'face' not in p:continue
            a,b,rx,ry=p['face'];x,y=s.map(a,b);e=((xx-x)/(rx*s.k))**2+((yy-y)/(ry*s.k))**2<.64;n.append(round(float((s.f[e]>.3).mean())*100,1) if e.any() else 0)
        return n or [0]

# ---------- 撕箔边：最厚的角放在离主角最远处，碰到脸就让开 ----------
def foil(photo,cfg,crop,seed):
    size(round(W*(crop[3]-crop[1])/(crop[2]-crop[0])));rg=np.random.default_rng(seed);c=Card(photo,cfg,crop,(0,0,W,H),(20,20,20))
    d=np.minimum(np.minimum(xx,W-xx),np.minimum(yy,H-yy));gp=blur(np.maximum(c.person,c.avoid*.6),40)
    emp=[1-gp[(np.abs(yy-cy)<H*.3)&(np.abs(xx-cx)<W*.34)].mean() for cy,cx in((0,0),(0,W),(H,W),(H,0))];dt=blur(np.abs(np.asarray(c.art.convert('L'),np.float32)/255-blur(np.asarray(c.art.convert('L'),np.float32)/255,6))*6,30)
    if not c.people:emp=[-dt[(np.abs(yy-cy)<H*.3)&(np.abs(xx-cx)<W*.34)].mean() for cy,cx in((0,0),(0,W),(H,W),(H,0))] # 没有主角：放在最空的角
    b0={'左上':0,'右上':1,'右下':2,'左下':3}.get(cfg.get('foil_corner'),int(np.argmax(emp)));cs=((0,0),(W,0),(W,H),(0,H));q0,q1=cs[b0],cs[(b0+2)%4]
    corner=118*np.exp(-(((xx-q0[0])/W)**2+((yy-q0[1])/H)**2)/.10)+92*np.exp(-(((xx-q1[0])/W)**2+((yy-q1[1])/H)**2)/.06)
    face=np.full((H,W),9.,np.float32)
    for t in cfg['subjects']:
        if 'face' not in t:continue
        a,b,p,q=t['face'];x,y=c.map(a,b);p=max(p*1.18*c.k,70);q=max(q*1.18*c.k,80);face=np.minimum(face,((xx-x)/p)**2+((yy-y)/q)**2)
    z=fbm(rg,150,6);edge=(20+corner+z*15)*np.clip((face-.92)/.35,0,1);m=edge-d+fbm(rg,24,4)*5
    bits=(edge+60-d+fbm(rg,26,4)*46>50)&(fbm(rg,17,3)>1.2);bits&=blur(c.person,3)<.05 # 碎屑不落在人身上，不然像衣服破洞
    m=np.where(bits,np.maximum(m,3),m);m=np.where((np.abs(fbm(rg,120,5))<.016)&(d>6),-3,m);m=np.where(face<1,-3,m);f=blur(np.clip(m/1.6+.5,0,1),.6)
    def ridge(cell,g):n=1-np.abs(fbm(rg,cell,3));n=blur(np.clip(n*.5+.4,0,1),1.3);y,x=np.gradient(n);return -x*g,y*g
    u=noise(rg,210)*.34;v=noise(rg,210)*.34
    for cell,g in((95,9),(40,5.5)):a,b=ridge(cell,g);u=u+np.clip(a,-.75,.75);v=v+np.clip(b,-.75,.75)
    c.put(f,u.astype(np.float32),v.astype(np.float32),(236,186,108),rg,.05);c.cover(lambda x,y,q:polar(x,y,lambda t:q*(1.12+.10*np.sin(3*t+x)+.07*np.sin(7*t+y)+.05*np.sin(13*t))),rg,(236,186,108));c.shadow(6,3,.5)
    return c,{'最厚的角':['左上','右上','右下','左下'][b0]}

# ---------- 涂鸦：红或蓝的箔笔，沿人描一圈，图案画在空处 ----------
def pick_color(c,box,want):
    X0,Y0,X1,Y1=box;hs=lambda a:np.array([colorsys.rgb_to_hsv(*p)[0] for p in a]);src='主角身上'
    def sat(a):mx,mn=a.max(1),a.min(1);return mx,(mx-mn)/(mx+1e-5)
    a=np.asarray(c.art,np.float32)[c.person>.5][::7]/255;mx,s=sat(a);h=hs(a);w=s**2*(mx>.12);w[(h<.12)|(h>.93)]*=.12 # 肤色几乎不算
    if not len(w) or w.mean()<.035:a=np.asarray(c.art,np.float32)[Y0:Y1,X0:X1][::3,::3].reshape(-1,3)/255;mx,s=sat(a);h=hs(a);w=np.where((s>.5)&(mx>.35),s**2,0);src='整张照片'
    if w.sum()<1e-3:src='照片没有颜色，默认';hu=.98
    else:hu=(np.histogram(h,24,(0,1),weights=w)[0].argmax()+.5)/24
    if want in('red','blue') and (want=='blue')!=(.25<hu<.80):hu,src={'red':.98,'blue':.625}[want],'指定'
    b=np.asarray(c.art,np.float32)[(c.person<.5)&(xx>X0)&(xx<X1)&(yy>Y0)&(yy<Y1)][::7]/255;_,wb=sat(b);z=np.angle((wb*np.exp(2j*np.pi*hs(b))).sum())/(2*np.pi)%1;gap=(hu-z+.5)%1-.5
    same=abs(gap)<.09 and wb.mean()>.12;cold=.25<hu<.80;deep=.625 if cold else .98;t=.85 if same or not cold else .55;hu=(hu+((deep-hu+.5)%1-.5)*t)%1
    hu=min(max(hu,.57),.645) if cold else (hu if hu>.94 or hu<.012 else (.012 if hu<.5 else .94)) # 只留蓝和红
    return tuple(int(v*255) for v in colorsys.hsv_to_rgb(hu,.81,.76)),('蓝' if cold else '红')+f'（{src}）'
def doodle(photo,cfg,crop,seed):
    size(56+round(928*(crop[3]-crop[1])/(crop[2]-crop[0]))+300);rg=np.random.default_rng(seed+1);box=X0,Y0,X1,Y1=56,56,W-56,H-300;c=Card(photo,cfg,crop,box,(246,243,237),10);M,why=pick_color(c,box,cfg.get('color','auto'));L=[];note={'颜色':why.split('（')[0],'和照片更搭的颜色':pick_color(c,box,'auto')[1]}
    def pen(pts,w=7,close=False,j=1.6,twice=True):
        p=np.array(pts+([pts[0]] if close else []),float);d=np.r_[0,np.cumsum(np.hypot(*np.diff(p,axis=0).T))];n=max(6,int(d[-1]/7));t=np.linspace(0,d[-1],n)
        for q in range(2 if twice else 1):
            ph=rg.random(4)*6;x=np.interp(t,d,p[:,0])+j*2*np.sin(t/31+ph[0])+j*np.sin(t/11+ph[1])+q*3;y=np.interp(t,d,p[:,1])+j*2*np.sin(t/27+ph[2])+j*np.sin(t/13+ph[3])+q*2
            for i in range(n-1):b=np.arctan2(y[i+1]-y[i],x[i+1]-x[i]);L.append(([(x[i],y[i]),(x[i+1],y[i+1])],w*(.8+.35*np.sin(i/n*3.1)),-np.sin(b)*.7,np.cos(b)*.5))
    def st(x,y,r,a=0):pen([(x+r*np.cos(a-np.pi/2+i*4*np.pi/5),y+r*np.sin(a-np.pi/2+i*4*np.pi/5)) for i in range(5)],6,True)
    def sp(x,y,r,a=0):pen([(x+r*t/12*np.cos(t),y+r*t/12*np.sin(t)) for t in np.linspace(0,12.5,60)],5,twice=False)
    def sq(x,y,l,a=0,n=4,h=13):pen([(x+l*(t-.5)*np.cos(a)-h*np.sin(t*n*6.28)*np.sin(a),y+l*(t-.5)*np.sin(a)+h*np.sin(t*n*6.28)*np.cos(a)) for t in np.linspace(0,1,60)],6,twice=False)
    def ht(x,y,r,a=0):pen(heart(x,y,r*.92,a,40),6,True)
    def fl(x,y,r,a=0):pen(flower(x,y,r*.92,.3+a,5),6,True);pen(polar(x,y,lambda t:r*.22+0*t,0,14),5,True,twice=False)
    def bolt(x,y,r,a=0):pen([(x+.15*r,y-r),(x-.45*r,y+.12*r),(x+.02*r,y+.08*r),(x-.15*r,y+r),(x+.5*r,y-.18*r),(x+.05*r,y-.12*r)],6,True)
    def snow(x,y,r,a=0):
        for q in range(3):
            b=a+q*np.pi/3;u,v=np.cos(b),np.sin(b);pen([(x-r*u,y-r*v),(x+r*u,y+r*v)],5,twice=False)
            for s in(-1,1):
                for d in(-.8,.8):pen([(x+s*r*.55*u,y+s*r*.55*v),(x+s*r*(.55*u+.38*np.cos(b+d)),y+s*r*(.55*v+.38*np.sin(b+d)))],4,twice=False,j=.6)
    def leaf(x,y,r,a=0): # 银杏叶
        a=a*2.2;ro=lambda u,v:(x+(u*np.cos(a)-v*np.sin(a))*r,y+(u*np.sin(a)+v*np.cos(a))*r);e=np.linspace(-1,1,60)
        rim=[(1.12*q,-.62-.36*np.sqrt(1-(abs(q)-.5)**2*3.2)+.62*np.exp(-(q/.10)**2)+.30*max(0,abs(q)-.72)) for q in e];side=[(1.12*(1-z)**1.7,.55-(1-z)*.80) for z in np.linspace(0,1,14)]
        pen([ro(-u,v) for u,v in side[::-1]]+[ro(*q) for q in rim]+[ro(u,v) for u,v in side],5.5,j=.7);pen([ro(0,.5),ro(.05,.85),ro(.20,1.2)],5,twice=False,j=.6)
        for q in(-.62,-.32,.32,.62):pen([ro(q*.25,.10),ro(q,-.62)],3,twice=False,j=.4)
    def note_(x,y,r,a=0):
        for d in(-.5,.5):pen(polar(x+d*r,y+r*.62,lambda t:r*(.16+.05*np.cos(2*t)),-.4,16),7,True)
        pen([(x-.28*r,y+.6*r),(x-.28*r,y-.7*r),(x+.72*r,y-.85*r),(x+.72*r,y+.6*r)],6)
    c.cover(lambda x,y,q:heart(x,y,q),rg,M)
    ends=[] # 天际线、山脊、树梢：贴着描一条实线，上面再跟一条虚线
    for tr in cfg['trace']:
        q=np.array([c.map(*v) for v in tr],float)
        for _ in range(2):q=np.r_[q[:1],np.stack([q[:-1]*.75+q[1:]*.25,q[:-1]*.25+q[1:]*.75],1).reshape(-1,2),q[-1:]]
        q=q[(q[:,0]>X0+10)&(q[:,0]<X1-10)&(q[:,1]>Y0+10)&(q[:,1]<Y1-10)]
        if len(q)<2:continue
        ends.append(q);up=q-[0,15];pen([tuple(v) for v in up],8,j=1.2);d=np.r_[0,np.cumsum(np.hypot(*np.diff(up,axis=0).T))]
        for a in np.arange(4,d[-1]-20,40):pen([(np.interp(z,d,up[:,0]),np.interp(z,d,up[:,1])-24) for z in np.linspace(a,a+24,5)],5,twice=False,j=.8)
        g=Image.new('L',(W,H));ImageDraw.Draw(g).polygon([(v[0],v[1]-44) for v in q]+[(q[-1][0],H),(q[0][0],H)],fill=255);c.avoid=np.maximum(c.avoid,np.asarray(g,np.float32)/255) # 图案只放在天上
    if len(ends)>1:
        z=np.concatenate(sorted(ends,key=lambda q:q[0,0]));g=Image.new('L',(W,H));ImageDraw.Draw(g).polygon([(v[0],v[1]-20) for v in z]+[(z[-1][0],H),(z[0][0],H)],fill=255);c.avoid=np.maximum(c.avoid,np.asarray(g,np.float32)/255)
    oth=blur(np.maximum.reduce([c.f*0]+c.people[:len(cfg['subjects'])]),30)
    for x,y,q in cfg['sun']: # 太阳、月亮、路灯：外面加一圈光芒
        x,y=c.map(x,y);q=max(q*c.k,26)+34
        for i in range(12):
            b=i*np.pi/6+.1;l=30 if i%2 else 46;z=[(x+(q+14)*np.cos(b),y+(q+14)*np.sin(b)),(x+(q+14+l)*np.cos(b),y+(q+14+l)*np.sin(b))]
            if all(X0+6<u<X1-6 and Y0+6<v<Y1-6 for u,v in z) and not any((np.hypot(e[:,0]-z[1][0],e[:,1]-15-z[1][1])<26).any() for e in ends) and max(oth[int(v),int(u)] for u,v in z)<.02:pen(z,7,twice=False)
        c.avoid=np.maximum(c.avoid,((xx-x)**2+(yy-y)**2<(q+70)**2).astype(np.float32))
    G=[] # 挨着的主角合成一组，只圈外面
    for m in c.people:
        nr=blur(m,14)>.02;hit=[q for q in G if (nr&(q>.5)).any()];G=[q for q in G if not any(q is t for t in hit)]+[np.maximum.reduce([m]+hit)]
    c.people=G;note['主角']=f"{len(c.people)} 组" if cfg['subjects'] or cfg['sun'] else '没有';bb=[];g=blur(c.person,30);inn=(xx>X0+8)&(xx<X1-8)&(yy>Y0+8)&(yy<Y1-8);bb+=[(q[:,0].min(),q[:,0].max(),q[:,1].min()-60,q[:,1].max()) for q in ends]
    for n,m in enumerate(G):
        gi=blur(m,26);gy,gx=np.gradient(gi);oth=sum((blur(o,20) for t,o in enumerate(G) if t!=n),np.zeros((H,W),np.float32));yp,xp=np.nonzero(m>.5);cx,cy=xp.mean(),yp.mean();ar=(xp.max()-xp.min()+yp.max()-yp.min())/2;bb.append((xp.min(),xp.max(),yp.min(),yp.max()))
        for lv,w,dash in((.16,8,0),(.045,5,1)):
            q=np.clip(w/2+.5-np.abs(gi-lv-.012*noise(rg,60)*(lv*4))/(np.hypot(gx,gy)+1e-5),0,1)*inn*(oth<.10);q[gi<.004]=0
            if dash:q*=(np.sin(np.arctan2(yy-cy,xx-cx)*ar/14)>-.25)
            q=blur(q,.7);c.put(q,np.clip(gx*60,-.8,.8),np.clip(-gy*60,-.8,.8),M,rg,.10)
    busy=((g>.03)|(c.avoid>.5)|~inn).astype(np.float64);I=np.pad(busy.cumsum(0).cumsum(1),((1,0),(1,0)))
    def clear(x,y,r):x0,x1,y0,y1=int(x-r),int(x+r),int(y-r),int(y+r);return x0>=0 and y0>=0 and x1<W and y1<H and I[y1,x1]-I[y0,x1]-I[y1,x0]+I[y0,x0]<1
    near=lambda x,y:min([999]*(not bb)+[np.hypot(max(a-x,0,x-b),max(p-y,0,y-q)) for a,b,p,q in bb]) if bb else 0;put=[];F=[st,fl,ht,bolt,sp,st,ht,fl,st,ht,sp,st];n=0;mo=[dict(snow=snow,leaf=leaf,note=note_,star=st,heart=ht,flower=fl,bolt=bolt,spiral=sp)[q] for q in cfg['motifs']]
    if mo:F=[mo[i%len(mo)] for i in range(12)]
    for r in(72,60,50,42) if cfg['motifs']==['leaf'] else (58,48,40,32,25,20):
        for _ in range(260):
            if n>=len(F) or sum(1 for p in put if p[2]==r)>=((3 if r<60 else 2) if cfg['motifs']==['leaf'] else 1 if r>50 else 2):break
            x,y=rg.uniform(X0,X1),rg.uniform(Y0,Y1)
            if near(x,y)<330 and clear(x,y,r+9) and all((x-a)**2+(y-b)**2>((r+q)*1.28)**2 for a,b,q in put):F[n](x,y,r,rg.uniform(-.35,.35));put.append((x,y,r));n+=1
    note['照片里的图案']=f'{n} 个'+('（空地太少，其余画到白边上）' if n<5 else '')
    m=np.zeros((H,W),np.float32);m[H-300:]=np.asarray(Image.open(os.path.join(HERE,'../assets/hi-there.png')).convert('L'),np.float32)/255;c.put(m,noise(rg,30)*.4,noise(rg,30)*.4,M,rg,.1) # 字是固定的图，不依赖电脑上的字体
    if n>=5:a,b,e=(mo+mo+mo)[:3] if mo else (ht,st,fl);a(W-296,H-160,38,.15);b(W-196,H-176,38,-.1);e(W-100,H-150,34);sq(W-205,H-72,250,-.02,6,9)
    else:
        a,b,e=(mo+mo+mo)[:3] if mo else (st,fl,ht);a(W-300,H-150,62,-.15);b(W-150,H-206,66);e(W-196,H-84,42,.2);sp(W-74,H-92,36);bolt(W-392,H-92,40)
        for x,y,r,q in((X0+6,Y0+70,34,st),(X1-4,Y0+150,32,ht),(X1-60,Y0-6,28,fl),(X0-2,Y1-190,30,fl)):
            if not (c.person[max(0,int(y-r)):int(y+r),max(0,int(x-r)):int(x+r)]>.5).any() or min([999]+[np.hypot(x-c.map(*p['face'][:2])[0],y-c.map(*p['face'][:2])[1])-max(p['face'][2:])*c.k for p in cfg['subjects'] if 'face' in p])>r*1.6:q(x,y,r,.1)
    c.lines(L,M,rg,.08)
    bgp=(c.person<.5)&inn;lu=np.asarray(c.art,np.float32)@np.array([.3,.55,.15],np.float32)/255;gy,gx=np.gradient(blur(lu,2));tx=np.hypot(gx,gy)[bgp].mean();dk=lu[bgp].mean();edge={'on':True,'off':False}.get(cfg.get('white_edge'));face=any('face' in q for q in cfg['subjects']);under=(dk<(.45 if face else .66) or tx>.016) if edge is None else edge;note['线条']='背景暗或花，垫了白边' if under else '背景干净，不垫白边'
    if under:
        u=np.clip(blur(np.asarray(Image.fromarray((c.f*255).astype(np.uint8)).filter(ImageFilter.MaxFilter(11)),np.float32)/255,1.2)*1.25,0,1)[...,None]*inn[...,None];sh=blur(np.roll(u[...,0],4,0),5)[...,None]*.35;A=np.asarray(c.art,np.float32)*(1-sh*(1-u));c.art=Image.fromarray((A*(1-u)+np.array([250,248,243])*u).astype(np.uint8))
    c.shadow(2.5,2,.22);return c,note

# ---------- 命令 ----------
def label_font(n): # 只用来写坐标数字，用 Pillow 自带的字体
    try:return ImageFont.load_default(n)
    except TypeError:return ImageFont.load_default()
def load(d):
    ph=Image.open(os.path.join(d,'photo.png')).convert('RGB');cfg=json.load(open(os.path.join(d,'card.json'),encoding='utf-8'));bad=[]
    OK=('people','avoid','crop_doodle','crop_foil','foil_corner','seed_doodle','seed_foil');cfg.pop('color',None);bad+=[f'没有「{k}」这一项，删掉它；能写的只有 '+'、'.join(OK) for k in cfg if k not in OK]
    if not cfg.get('people'):bad.append('people 是空的：涂鸦和撕箔边只用于有人的照片，没有人请改用 spot.py')
    if bad:sys.exit('card.json 要改：\n- '+'\n- '.join(bad))
    cfg['subjects']=cfg['people']
    for k in('trace','sun','cover','motifs','avoid'):cfg[k]=cfg.get(k) or []
    if not(cfg['subjects'] or cfg['trace'] or cfg['sun'] or cfg['motifs']):sys.exit('card.json 是空的：至少写 subjects、trace、sun、motifs 里的一样')
    if cfg.get('white_edge','auto') not in('auto','on','off'):bad.append('white_edge 只能写 auto、on、off')
    for i,p in enumerate(cfg['subjects'],1):
        if 'ellipse' in p:a,b,u,v=p['ellipse'];p['outline']=[[a+u*math.cos(z*.2618),b+v*math.sin(z*.2618)] for z in range(24)]
        if len(p.get('outline',[]))<4:bad.append(f'第 {i} 个主角的轮廓少于 4 个点')
        elif 'face' in p:
            if len(p['face'])!=4:bad.append(f'第 {i} 个主角的 face 要写成 [中心x, 中心y, 横半径, 竖半径]');del p['face'];continue
            i_=Image.new('L',ph.size);ImageDraw.Draw(i_).polygon([tuple(v) for v in p['outline']],fill=255);x,y=p['face'][:2]
            if not(0<=x<ph.width and 0<=y<ph.height and i_.getpixel((int(x),int(y)))):bad.append(f'第 {i} 个主角的脸不在它自己的轮廓里')
    for k in('sun','cover'):
        if any(len(v)!=3 for v in cfg[k]):bad.append(k+' 里每一项要写成 [中心x, 中心y, 半径]')
    if any(len(v)<2 for v in cfg['trace']):bad.append('trace 里每条线至少两个点')
    if any(m not in('snow','leaf','note','star','heart','flower','bolt','spiral') for m in cfg['motifs']):bad.append('motifs 只能从 snow leaf note star heart flower bolt spiral 里选')
    for s in('doodle','foil'):
        k='crop_'+s;c=cfg.setdefault(k,[0,0,ph.width,ph.height])
        if not(0<=c[0]<c[2]<=ph.width and 0<=c[1]<c[3]<=ph.height):bad.append(f'{k} 超出照片范围 {ph.size}');continue
        r=(c[2]-c[0])/(c[3]-c[1])
        if not .55<=r<=1.6:bad.append(f'{k} 的宽高比是 {r:.2f}，请裁到 0.55 到 1.6 之间')
        for i,p in enumerate(cfg['subjects'],1):
            if len(p.get('face',[]))==4:
                x,y,a,b=p['face']
                if x-a<c[0] or x+a>c[2] or y-b<c[1] or y+b>c[3]:bad.append(f'{k} 切到了第 {i} 个主角的脸')
    if cfg.get('foil_corner','auto') not in('auto','左上','右上','右下','左下'):bad.append('foil_corner 只能写 auto、左上、右上、右下、左下')
    if bad:sys.exit('card.json 要改：\n- '+'\n- '.join(bad))
    return ph,cfg
def prep(src,d):
    os.makedirs(d,exist_ok=True);tmp=None
    if src.lower().endswith(('.heic','.heif')):
        tmp=os.path.join(d,'_heic.png')
        if not shutil.which('sips'):sys.exit('这是 HEIC 照片，请先转成 JPG')
        subprocess.run(['sips','-s','format','png',src,'--out',tmp],stdout=subprocess.DEVNULL,check=True)
    ph=ImageOps.exif_transpose(Image.open(tmp or src)).convert('RGB')
    if tmp:os.remove(tmp)
    if ph.width>2000 or ph.height>2200:ph.thumbnail((2000,2200),Image.LANCZOS)
    ph.save(os.path.join(d,'photo.png'));g=ph.copy();q=ImageDraw.Draw(g,'RGBA');st=100 if max(ph.size)>700 else 50;f=label_font(max(13,st//5))
    for x in range(0,ph.width,st):q.line([(x,0),(x,ph.height)],fill=(255,255,0,150));[(q.rectangle([x+1,y+1,x+st*.44,y+st*.24],fill=(0,0,0,150)),q.text((x+3,y+1),str(x),fill=(255,255,0),font=f)) for y in range(0,ph.height,st*4)]
    for y in range(0,ph.height,st):q.line([(0,y),(ph.width,y)],fill=(0,255,255,150));[(q.rectangle([x+st*.5,y+1,x+st*.98,y+st*.24],fill=(0,0,0,150)),q.text((x+st*.52,y+1),str(y),fill=(0,255,255),font=f)) for x in range(0,ph.width,st*4)]
    g.save(os.path.join(d,'grid.png'));print(f'照片 {ph.width}×{ph.height}。坐标都按这个尺寸写。\n先确认看得清主角的脸。只有背影、认不出五官的不用这个脚本，换 spot.py（用户点名要涂鸦或撕箔边的除外）。\n看 photo.png 认主角，看 grid.png 读坐标（黄字是横坐标 x，青字是竖坐标 y）。')
def outline(d):
    ph,cfg=load(d);q=ImageDraw.Draw(ph);f=label_font(26)
    for i,p in enumerate(cfg['subjects'],1):
        o=[tuple(v) for v in p['outline']];q.line(o+[o[0]],fill=(255,0,0),width=4);q.text(o[0],str(i),fill=(255,0,0),font=f)
        if 'face' in p:x,y,a,b=p['face'];q.ellipse((x-a,y-b,x+a,y+b),outline=(0,255,0),width=4)
    for a in cfg['trace']:q.line([tuple(v) for v in a],fill=(255,0,255),width=5)
    for x,y,a in cfg['sun']:q.ellipse((x-a,y-a,x+a,y+a),outline=(255,0,0),width=4)
    for x,y,a in cfg['cover']:q.ellipse((x-a,y-a,x+a,y+a),outline=(0,255,255),width=5)
    for a in cfg.get('avoid',[]):a=[tuple(v) for v in a];q.line(a+[a[0]],fill=(255,150,0),width=4)
    q.rectangle(cfg['crop_doodle'],outline=(40,120,255),width=5);c=cfg['crop_foil'];q.rectangle([c[0]+6,c[1]+6,c[2]-7,c[3]-7],outline=(255,215,0),width=5)
    ph.save(os.path.join(d,'outline.png'));print('画好了 outline.png：红＝主角，绿＝脸，紫＝沿着描的线，青＝要盖住的，橙＝避开，蓝框＝涂鸦取景，黄框＝撕箔边取景。')
def make(d,picks,draft=False):
    fmt=None if draft else load_fmt(d);ph,cfg=load(d);out=os.path.join(d,'成品');no=[];view=[]
    for p in picks:
        n,s,color=PICK[p];seed=zlib.crc32(str(cfg.get('seed_'+s,os.path.basename(os.path.abspath(d)))).encode());c,note=(doodle if s=='doodle' else foil)(ph,dict(cfg,color=color),[int(v) for v in cfg['crop_'+s]],seed);fc=c.on_faces();note['脸上的箔']='没有' if max(fc)<1 else f'每张脸占比 {fc}%，要改'
        print(f'【{p} {n}】'+'；'.join(f'{a}：{b}' for a,b in note.items()));g=c.shine(s);sh=Image.new('RGB',(3*560,680))
        for i,(x,y) in enumerate(((-16,6),(1,0),(16,-6))):sh.paste(g.image(x,y,560,680,2),(i*560,0))
        sh.save(os.path.join(d,f'check-{n}.png'))
        if draft:v=g.front(*STILL);v.thumbnail((520,640),Image.LANCZOS);view.append((p,v));continue
        os.makedirs(out,exist_ok=True);w=1080;h=round(w*H/W/2)*2;g.front(*STILL).save(os.path.join(out,n+'.png'))
        if not live(g,out,n,w,h,fmt):no.append(n)
    print('检查图：'+'、'.join(f'check-{PICK[p][0]}.png' for p in picks)+'（三个角度）。'+('' if draft else '成品在「成品」文件夹。'))
    if no:print('会动的版本没有出：缺少 ffmpeg。运行 python3 -m pip install imageio-ffmpeg，再 make 一次。静态图已经出好了。')
    if len(view)>1:
        t=max(im.height for _,im in view);v=Image.new('RGB',(len(view)*560,140+t),(32,31,29));q=ImageDraw.Draw(v);f=label_font(44)
        for i,(p,im) in enumerate(view):v.paste(im,(i*560+(560-im.width)//2,108+(t-im.height)//2));x=i*560+280;q.ellipse((x-36,18,x+36,90),fill=(246,243,237));q.text((x,54),p,fill=(32,31,29),font=f,anchor='mm')
        v.save(os.path.join(d,'选风格.png'));u=os.path.abspath(os.path.join(d,'选风格.png'));print(f'检查图没问题以后，把这张图直接发在对话里，和问题放在同一条消息：{u}\n问他要哪一种：{MENU}。等他回答了再 make。只写在文档或附件里不算；对话框显示不了图片，就把上面的路径给他，请他打开看。')
if __name__=='__main__':
    a=sys.argv[1:]
    if len(a)==4 and a[0]=='prep' and is_fmt(a[3]):prep(a[1],a[2]);save_fmt(a[2],a[3])
    elif len(a) in(3,4) and a[0]=='prep':sys.exit('还没选格式。'+ASK+'，比如：foil.py prep 照片 工作目录 A。')
    elif len(a)==2 and a[0]=='outline':outline(a[1])
    elif len(a)>=2 and a[0] in('make','draft'):
        if a[0]=='make' and len(a)>3 and is_fmt(a[-1]):save_fmt(a[1],a.pop())
        bad=[p for p in a[2:] if p not in PICK]
        if bad:sys.exit(f'没有「{bad[0]}」这种风格。只能写编号：{MENU}')
        if a[0]=='make' and len(a)==2:sys.exit(f'还没选风格，不出成品。先 draft，把 选风格.png 发给用户，问他要哪一种：{MENU}。他回答后把编号写在后面，比如：foil.py make 工作目录 1。用户一开始就说了要哪种，直接写那个编号。')
        make(a[1],a[2:] or list(PICK),a[0]=='draft')
    else:sys.exit(__doc__)
