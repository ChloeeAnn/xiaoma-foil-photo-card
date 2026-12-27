# 作者 xiaoma，© 2026 保留所有权利。个人免费使用，不可商用，条款见 LICENSE.txt
"""反光和实况图：不需要浏览器。Shine 按角度算出卡片的样子，live() 把一段晃动存成 iPhone 实况图。"""
import os,sys,math,uuid,struct,shutil,plistlib,subprocess
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image,ImageFilter
for _s in(sys.stdout,sys.stderr): # Windows 的命令行默认打不出中文
    try:_s.reconfigure(encoding='utf-8')
    except Exception:pass
BG=(33,31,30);Z=4.0;D=5.0
STILL=(-6,3) # 静态图和实况封面用的角度

def _h(x,y):
    x=np.mod(x*np.float32(123.34),1);y=np.mod(y*np.float32(456.21),1);d=x*(x+np.float32(45.32))+y*(y+np.float32(45.32));return np.mod((x+d)*(y+d),1)
def _n(x,y):
    i,j=np.floor(x),np.floor(y);f,g=x-i,y-j;f=f*f*(3-2*f);g=g*g*(3-2*g);a,b,c,d=_h(i,j),_h(i+1,j),_h(i,j+1),_h(i+1,j+1);return a+(b-a)*f+((c-a)+(a-b-c+d)*f)*g
def _ss(a,b,x):t=np.clip((x-a)/(b-a),0,1);return t*t*(3-2*t)
def _room(rx,ry): # 看不见的「房间」：暗屋子里几块亮光，箔照出来的就是它
    x=.88*rx-.47*ry;y=.47*rx+.88*ry;L=.13+.20*_ss(-.7,.7,y)
    for k,cx,cy,sx,sy,e in((.92,-.30,.12,.17,.62,.05),(.62,.16,.10,.055,.7,.035),(.85,.62,-.05,.15,.6,.06),(.55,-.86,0,.12,.7,.06)):
        L=L+k*(1-_ss(-e,e,np.abs(x-cx)-sx))*(1-_ss(-e,e,np.abs(y-cy)-sy))
    return L
def _rot(x,y):
    a,b=math.radians(x),math.radians(y);ca,sa,cb,sb=math.cos(a),math.sin(a),math.cos(b),math.sin(b);return np.array([[ca,sa*sb,sa*cb],[0,cb,-sb],[-sa,ca*sb,ca*cb]],np.float32)

class Shine:
    def __init__(s,art,f,nx,ny,style):
        A=np.asarray(art,np.float32)/255;H,W=f.shape;s.W,s.H=W,H;s.card=W/H;s.style=style
        v,u=np.mgrid[0:H,0:W].astype(np.float32);u=(u+.5)/W;v=1-(v+.5)/H;px=(u*2-1)*s.card;py=v*2-1;Px=u*s.card;Py=v
        b=np.asarray(Image.fromarray((f*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.1)),np.float32)/255*1.4 # 箔边缘压凹的高度
        gx=np.zeros_like(b);gy=gx.copy();gx[:,1:-1]=b[:,2:]-b[:,:-2];gy[1:-1]=b[:-2]-b[2:];gx*=.65;gy*=.65
        paper=np.dstack([-gx*.12,-gy*.12,np.ones_like(gx)]);paper/=np.linalg.norm(paper,axis=2,keepdims=True)
        s.pc=A*(1+(_n(Px*420,Py*420)-.5)*.035)[...,None];s.pn=paper;s.o=o=f>.003;P,Q=Px[o],Py[o];s.px,s.py=px[o],py[o];s.f=f[o][:,None];s.c=A[o]
        fine=_n(P*900,Q*900)-.5;mid=_n(P*230,Q*230)-.5
        n1=fine*.045+mid*.028+(_n(P*9,Q*9)-.5)*.045+nx[o]*.17-gx[o]*.10
        n2=(_n(P*880+40,Q*880+40)-.5)*.045+(_n(P*40,Q*620)-.5)*.022+(_n(P*8+7,Q*8+7)-.5)*.045+ny[o]*.17-gy[o]*.10
        N=np.stack([n1,n2,np.ones_like(n1)],1);s.N=N/np.linalg.norm(N,axis=1,keepdims=True);s.grain=1+fine*.30+mid*.20
        dx=np.maximum(np.abs(px)-s.card+.035,0);dy=np.maximum(np.abs(py)-1+.035,0);s.al=np.clip((.035-np.hypot(dx,dy))*H/2+.5,0,1)
    def ramp(s,L):
        c=s.c
        if s.style=='doodle':k=(c*.42,c*.95,np.minimum(c*1.35+np.float32([.06,.10,.12]),1),np.minimum(c*1.3+np.float32([.34,.40,.36]),1))
        else:L=L*.96+.03;k=(c*np.float32([.66,.57,.46]),c*np.float32([.88,.82,.74]),np.minimum(c*1.10,1),np.minimum(c*1.05+np.float32([.09,.13,.24]),1))
        t=L[:,None];m=lambda a,b,q:a+(b-a)*q
        return np.where(t<.38,m(k[0],k[1],t/.38),np.where(t<.76,m(k[1],k[2],(t-.38)/.38),m(k[2],k[3],np.minimum((t-.76)/.3,1))))
    def paper(s,x,y):
        R=_rot(x,y);l=np.float32([-.35,.5,1]);l/=np.linalg.norm(l);return s.pc*(.80+.24*np.maximum(s.pn@(R.T@l),0))[...,None]
    def face(s,x,y,light=None):
        """卡面本身在这个角度的颜色（还没有倾斜）"""
        R=_rot(x,y);col=s.paper(*(light or(x,y)))
        N=s.N@R.T;wp=np.outer(s.px,R[:,0])+np.outer(s.py,R[:,1]);E=-wp;E[:,2]+=D;E/=np.linalg.norm(E,axis=1,keepdims=True)
        r=2*(E*N).sum(1)[:,None]*N-E;L=np.maximum(_room(r[:,0],r[:,1])*s.grain,0);col[s.o]=col[s.o]*(1-s.f)+s.ramp(L)*s.f;return np.clip(col,0,1)
    def front(s,x,y,w=None,h=None,light=None):
        """正面、满幅、没有背景。x、y 只决定箔的反光；light 是照在纸和照片上的光，动起来时固定住，没烫的地方就不会忽明忽暗"""
        im=Image.fromarray((s.face(x,y,light or(x,y))*255+.5).astype(np.uint8));return im.resize((w,h),Image.LANCZOS) if w else im
    def image(s,x,y,w,h,ss=1,bg=BG):
        """倾斜以后的画面，w×h。只用来出检查图"""
        R=_rot(x,y);W2,H2=w*ss,h*ss;asp=W2/H2;z=min(Z,Z*asp/s.card)
        def inv(sc,off): # 画面像素 → 卡面坐标
            M=np.array([[R[0,0]*sc*z/asp,R[0,1]*sc*z/asp,off[0]*z/asp],[R[1,0]*sc*z,R[1,1]*sc*z,off[1]*z],[-R[2,0]*sc,-R[2,1]*sc,D-off[2]]],float)
            return np.linalg.inv(M)@np.array([[2/W2,0,-1],[0,-2/H2,1],[0,0,1]])
        G=np.array([[s.W/2/s.card,0,s.W/2],[0,-s.H/2,s.H/2],[0,0,1]])@inv(1,(0,0,0));G/=G[2,2]
        a=s.al[...,None];src=Image.fromarray((np.dstack([s.face(x,y)*a,a])*255+.5).astype(np.uint8),'RGBA') # 先乘好透明度
        pad=Image.new('RGBA',(s.W+8,s.H+8));pad.paste(src,(4,4));T=np.array([[1,0,4],[0,1,4],[0,0,1]])@G;T/=T[2,2]
        q=pad.convert('RGBa') if 0 else pad;q=np.asarray(q.transform((W2,H2),Image.PERSPECTIVE,T.ravel()[:8],Image.BICUBIC),np.float32)
        S=inv(1.16,(.05,-.09,-.35));vv,uu=np.mgrid[0:H2:4,0:W2:4].astype(np.float32);p=np.tensordot(S,np.stack([uu+2,vv+2,np.ones_like(uu)]),1);u=p[0]/p[2]/s.card;v=p[1]/p[2]
        d=np.hypot(np.maximum(np.abs(u)-.76,0),np.maximum(np.abs(v)-.76,0))/.24;k=(1-_ss(0,1,d))**2*.5
        k=np.asarray(Image.fromarray(k.astype(np.float32)).resize((W2,H2),Image.BILINEAR))[...,None]
        out=np.float32(bg)*(1-k)*(1-q[...,3:]/255)+q[...,:3];im=Image.fromarray(np.clip(out+.5,0,255).astype(np.uint8));return im.resize((w,h),Image.BOX) if ss>1 else im

# ---------- 要哪种格式：用户选，prep 时记下来 ----------
FMT={'A':'iPhone 实况图＋静态图','B':'安卓视频＋静态图','C':'两种都要＋静态图'}
ASK='先问用户要哪种格式：'+'；'.join(f'{k} {v}' for k,v in FMT.items())+'。等他回答再继续，不要替他选。他已经说过用什么手机，就直接写对应的字母'
def is_fmt(v):return v.upper() in FMT
def save_fmt(d,v):
    if not os.path.isdir(d):sys.exit(f'找不到工作目录：{d}')
    with open(os.path.join(d,'格式.txt'),'w',encoding='utf-8') as q:q.write(v.upper())
def load_fmt(d):
    try:v=open(os.path.join(d,'格式.txt'),encoding='utf-8').read().strip().upper()
    except OSError:v=''
    if v not in FMT:sys.exit('还没选格式。'+ASK+'，加在 make 命令的最后面。')
    return v

# ---------- 实况图 ----------
def ffmpeg():
    p=os.environ.get('FFMPEG') or shutil.which('ffmpeg')
    if p:return p
    try:import imageio_ffmpeg;return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:return None
def _box(t,*b):b=b''.join(b);return struct.pack('>I4s',8+len(b),t)+b
def _walk(b,i,e):
    while i<e:n,t=struct.unpack('>I4s',b[i:i+8]);n=n if n>1 else struct.unpack('>Q',b[i+8:i+16])[0] if n==1 else e-i;yield t,i,n;i+=n
def _mark(path,uid): # 写进配对编号，再加一条「封面在第几秒」的轨道，苹果相册靠这两样认实况图
    b=open(path,'rb').read();mv,i0,n0=[q for q in _walk(b,0,len(b)) if q[0]==b'moov'][0];assert i0+n0==len(b),'moov 不在文件末尾'
    moov=bytearray(b[i0:]);kids=list(_walk(moov,8,len(moov)));_,i,n=[q for q in kids if q[0]==b'mvhd'][0];ts,dur=struct.unpack('>II',moov[i+20:i+28]);nid=struct.unpack('>I',moov[i+n-4:i+n])[0];moov[i+n-4:i+n]=struct.pack('>I',nid+1)
    smp=struct.pack('>IIb',9,1,0);off=i0+8;fb=b'\0\0\0\0';mat=struct.pack('>9I',65536,0,0,0,65536,0,0,0,1<<30)
    key=_box(b'keyd',b'mdta',b'com.apple.quicktime.still-image-time')+_box(b'dtyp',struct.pack('>II',0,65));keys=_box(b'keys',struct.pack('>II',8+len(key),1)+key)
    stbl=_box(b'stbl',_box(b'stsd',fb,struct.pack('>I',1),_box(b'mebx',b'\0'*6,struct.pack('>H',1),keys)),_box(b'stts',fb,struct.pack('>III',1,1,max(1,ts//30))),_box(b'stsc',fb,struct.pack('>IIII',1,1,1,1)),_box(b'stsz',fb,struct.pack('>II',9,1)),_box(b'stco',fb,struct.pack('>II',1,off)))
    dt=max(1,ts//30);trak=_box(b'trak',_box(b'tkhd',struct.pack('>I',15),struct.pack('>IIIII',0,0,nid,0,dt),b'\0'*8,struct.pack('>hhhH',0,0,0,0),mat,struct.pack('>II',0,0)),_box(b'tref',_box(b'cdsc',struct.pack('>I',1))),
        _box(b'mdia',_box(b'mdhd',fb,struct.pack('>IIIIHH',0,0,ts,dt,0x55C4,0)),_box(b'hdlr',fb,b'mhlrmeta',b'\0'*12,b'\0'),_box(b'minf',_box(b'gmhd',_box(b'gmin',fb,struct.pack('>HHHHhH',64,32768,32768,32768,0,0))),_box(b'dinf',_box(b'dref',fb,struct.pack('>I',1),_box(b'url ',b'\0\0\0\1'))),stbl)))
    j=[q for q in kids if q[0]==b'trak'][-1];j=j[1]+j[2];moov[j:j]=trak;k2=b'com.apple.quicktime.content.identifier';moov+=_box(b'meta',_box(b'hdlr',fb,fb,b'mdta',b'\0'*12,b'\0'),_box(b'keys',fb,struct.pack('>I',1),_box(b'mdta',k2)),_box(b'ilst',_box(b'\0\0\0\1',_box(b'data',struct.pack('>II',1,0),uid.encode()))));moov[:4]=struct.pack('>I',len(moov));open(path,'wb').write(b[:i0]+_box(b'mdat',smp)+bytes(moov))
def live(sh,out,name,w,h,fmt,still=STILL,cover=None,sec=3.0,fps=30):
    """按用户选的格式在 out 里写：A 出 name-iPhone实况.pvt（苹果的实况图包：JPG、MOV 加一个 metadata.plist，Mac 上显示成一个文件，直接隔空投送就是实况图），B 出 name-安卓视频.mp4，C 两样都出。没选的那样，上次留下的会清掉，免得新旧混在一起。始终正面满幅，不露背景，只有反光扫一圈再回到原处，首尾和封面接得上。"""
    ff=ffmpeg()
    if not ff:return False
    one=name+'-iPhone实况';folder=os.path.join(out,one+'.pvt');mp4=os.path.join(out,name+'-安卓视频.mp4');shutil.rmtree(folder,ignore_errors=True);os.makedirs(folder)
    if os.path.exists(mp4):os.remove(mp4)
    uid=str(uuid.uuid4()).upper();n=int(sec*fps);a0=math.asin(still[0]/17);b0=math.asin(still[1]/7);mov=os.path.join(folder,one+'.MOV')
    ang=lambda i:(17*math.sin(a0+2*math.pi*i/n),7*math.sin(b0+2*math.pi*i/n))
    pr=subprocess.Popen([ff,'-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{w}x{h}','-r',str(fps),'-i','-','-vf','scale=out_color_matrix=bt709:out_range=tv','-c:v','libx264','-preset','medium','-crf','18','-pix_fmt','yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-f','mov',mov],stdin=subprocess.PIPE)
    k=min(4,os.cpu_count() or 1)
    with ThreadPoolExecutor(k) as ex:
        for i in range(0,n+1,k):
            for im in ex.map(lambda j:sh.front(*ang(j),w,h,still),range(i,min(i+k,n+1))):pr.stdin.write(im.tobytes())
    pr.stdin.close()
    if pr.wait():sys.exit('实况图的视频没有生成成功')
    if fmt!='A' and subprocess.run([ff,'-y','-loglevel','error','-i',mov,'-c','copy','-movflags','+faststart',mp4]).returncode:sys.exit('安卓视频没有生成成功')
    if fmt=='B':shutil.rmtree(folder);return True
    _mark(mov,uid);t=uid.encode()+b'\0';note=b'Apple iOS\0\0\1MM'+struct.pack('>HHHIII',1,0x11,2,len(t),32,0)+t;ex=b'Exif\0\0MM\0*'+struct.pack('>IHHHIIIHHHIII',8,1,0x8769,4,1,26,0,1,0x927C,7,len(note),44,0)+note
    (cover.resize((w,h),Image.LANCZOS) if cover else sh.front(*still,w,h)).save(os.path.join(folder,one+'.JPG'),quality=95,subsampling=0,exif=ex)
    with open(os.path.join(folder,'metadata.plist'),'wb') as q:plistlib.dump({'PFVideoComplementMetadataVersionKey':'1'},q,fmt=plistlib.FMT_BINARY)
    return True
