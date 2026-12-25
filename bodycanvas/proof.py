"""Build inspectable camera / raw+filtered tracking / actual-neural proof frames.

Reads the exact saved generation receipts. This first view displays raw neural
outputs; it does not silently add graphics or relabel an offline replay live.
"""
import argparse
import json
from pathlib import Path

from .recording import native_path
from .tracking import POSE_BONES,HAND_BONES,FACE_LINES


def read_image(path,flags=None):
    """Use Python's Unicode/UNC file API rather than OpenCV's native path API."""
    import cv2
    import numpy as np
    image=cv2.imdecode(np.frombuffer(Path(path).read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR if flags is None else flags)
    if image is None:raise ValueError("Saved proof image could not be decoded: "+str(path))
    return image


def fit(image,width,height):
    import cv2
    h,w=image.shape[:2];scale=min(width/w,height/h);nw,nh=round(w*scale),round(h*scale)
    small=cv2.resize(image,(nw,nh),interpolation=cv2.INTER_AREA)
    left,top=(width-nw)//2,(height-nh)//2
    return cv2.copyMakeBorder(small,top,height-nh-top,left,width-nw-left,cv2.BORDER_REPLICATE)


def text(image,value,x,y,scale=.46,color=(220,227,228)):
    import cv2
    cv2.putText(image,str(value),(x,y),cv2.FONT_HERSHEY_SIMPLEX,scale,color,1,cv2.LINE_AA)


def overlay(camera,signals):
    import cv2
    image=(fit(camera,640,360)*.42).astype("uint8")
    h,w=camera.shape[:2];scale=min(640/w,360/h);left=(640-round(w*scale))//2;top=(360-round(h*scale))//2
    def coordinate(p):
        if p is None:return None
        if not(0<=p.get("x",-1)<=1 and 0<=p.get("y",-1)<=1):return None
        return (round(left+p["x"]*w*scale),round(top+p["y"]*h*scale))
    def draw(points,bones,color,radius=2):
        xy=[coordinate(p)for p in points]
        for a,b in bones:
            if max(a,b)<len(xy)and xy[a]is not None and xy[b]is not None:
                cv2.line(image,xy[a],xy[b],color,1,cv2.LINE_AA)
        for p in xy:
            if p is not None:cv2.circle(image,p,radius,color,-1,cv2.LINE_AA)
    raw=signals["raw"]
    for key,bones in (("pose",POSE_BONES),("face",FACE_LINES)):
        points=[p["raw"]if p["available"]else None for p in raw.get(key,[])]
        draw(points,bones,(134,134,72),1)
    draw(signals["pose"],POSE_BONES,(232,244,246),2)
    draw(signals["face"],FACE_LINES,(167,207,127),1)
    for hand in signals["hands"]:
        color=(206,162,245)if hand["track"]%2 else(109,206,247)
        draw(hand["points"],HAND_BONES,color,2)
        for index in (4,8,12,16,20):
            if index<len(hand["points"]):
                p=coordinate(hand["points"][index])
                if p is not None:text(image,index,p[0]+3,p[1]-3,.3,color)
    return image


def compose(camera,neural,depth,receipt,*,presentation=False,neural_source_time=None):
    import numpy as np
    import cv2
    image=np.full((552,1920,3),(22,19,18),np.uint8)
    signals=receipt["signals"];features=signals["features"];availability=signals["availability"]
    panels=(fit(camera,640,360),overlay(camera,signals),fit(neural,640,360))
    dream_title="GENERATED WORLD / SPATIAL PRESENTATION"if presentation else"DREAMSCAPE / RAW NEURAL OUTPUT"
    for i,(panel,title)in enumerate(zip(panels,("CAMERA / ORIGINAL CAPTURE","MEDIAPIPE / SOURCE-CLOCK SIGNALS",dream_title))):
        image[56:416,i*640:(i+1)*640]=panel;text(image,title,i*640+16,26,.55)
    text(image,f"source {receipt['sourceTime']:.3f}s  |  frame {receipt['sourceFrame']}",16,47,.4)
    text(image,"muted teal: observed   ivory: filtered   color: hands / face",656,47,.4)
    text(image,f"SDXL-Turbo  |  {receipt['generationSeconds']*1000:.1f}ms model path",1296,47,.4)
    if neural_source_time is not None:
        text(image,f"neural source {neural_source_time:.3f}s | source age {1000*(receipt['displayTime']-neural_source_time):.0f}ms",1296,429,.36)
    text(image,"Time-aligned video / landmarks; separate clocks"if receipt.get('cameraJoin')else"Same captured JPEG and landmark frame",16,442,.43)
    text(image,"Offline replay; actual generation cost shown separately",16,465,.41)
    text(image,"Camera image preserved; display resize only",16,488,.43)
    text(image,f"pose {availability['pose']}/33  face {availability['face']}  hands {availability['hands']}  tips {availability['fingertips']}",656,442)
    def value(key,precision=2):
        v=features.get(key,{}).get("value")
        return "unavailable"if v is None else f"{v:.{precision}f}"
    text(image,f"mouth ratio {value('mouth_aperture')}  head offset {value('head_lateral_offset')} eye-spans",656,465,.4)
    text(image,f"estimated shoulder {value('world_shoulder_width')} m  arm straight L {value('world_left_arm_extension')} R {value('world_right_arm_extension')}",656,488,.39)
    import statistics
    confidences=[p['confidence']for p in signals['raw']['pose']if p.get('confidence')is not None]
    confidence="unavailable"if not confidences else f"{statistics.median(confidences):.2f}"
    text(image,f"pose visibility median {confidence}; {33-availability['pose']} unavailable joints",656,510,.38)
    text(image,"Hand/face confidence: unavailable in this recording",656,532,.38)
    depth_small=cv2.applyColorMap(fit(depth,144,80),cv2.COLORMAP_TURBO)
    image[436:516,1296:1440]=depth_small
    text(image,"Actual camera depth",1456,450,.43)
    text(image,"Relative inverse depth",1456,473,.4)
    text(image,f"ControlNet scale {receipt['depthScale']:.2f}",1456,496,.4)
    text(image,"Relative camera depth: near red / far blue",1296,537,.4)
    return image


def compose_stream(camera,neural,depth,receipt):
    import numpy as np
    import cv2
    import textwrap
    image=np.full((780,1920,3),(22,19,18),np.uint8)
    image[:552]=compose(camera,neural,depth,receipt)
    c=receipt['story']
    text(image,f"STORY {c['phase']+1}/4  |  {c['title']}  |  {c['elapsed']:.1f}s",20,582,.7)
    text(image,f"Captured input {receipt['cameraSourceTime']:.3f}s | independently paced neural generation",20,610,.43)
    text(image,f"Prompt transition to this beat: {100*c['promptWeight']:.0f}%",20,635,.47)
    for n,line in enumerate(textwrap.wrap(c['prompt'],width=130)):
        text(image,line,20,663+n*24,.48)
    if receipt.get('bodyFlow'):
        text(image,'Body-driven noise remains active through prompt-led scenes; RAW NEURAL view',20,765,.48,(139,239,205))
    elif c['cameraIndependent']:
        text(image,'PROMPT ONLY: camera, pose, depth and body field excluded',20,765,.55,(139,239,205))
    else:text(image,'Camera and body perturb the neural input; no display warp or crossfade',20,765,.5)
    for n,(label,value,limit)in enumerate((('Camera input',c['cameraMix'],1),('Imagination',c['strength'],1),
            ('Feedback',c['feedback'],1),('Noise travel / min',c['noiseTravel'],4))):
        y=583+n*49;text(image,label,1310,y,.48);text(image,f'{value:.2f}',1820,y,.48)
        cv2.rectangle(image,(1310,y+9),(1880,y+17),(62,65,60),-1)
        cv2.rectangle(image,(1310,y+9),(1310+round(570*value/limit),y+17),(166,220,166),-1)
    return image


def compose_flow(camera,displayed,depth,receipt,controls,*,neural_age=0.,display_fps=None):
    image=compose_stream(camera,displayed,depth,receipt)
    image[:55,1280:]=(22,19,18)
    text(image,'BODY FLOW + NEURAL WORLD / HYBRID',1296,26,.51)
    cadence=f'{display_fps}Hz presentation'if display_fps else'request-driven preview'
    text(image,f'{cadence} | neural age {neural_age*1000:.0f}ms',1296,47,.42)
    image[742:]=(22,19,18)
    text(image,f"Body {controls['bodyGain']:.2f} | trace half-life {controls['traceSeconds']:.2f}s | curl {controls['curl']:.2f} | latest neural image, no recursive warp",20,765,.5)
    return image


def build(run,out):
    import cv2
    from .images import write_image
    out.mkdir(parents=True,exist_ok=False);rows=[]
    for i,line in enumerate((run/"frames.jsonl").open()):
        r=json.loads(line);camera=cv2.imdecode(__import__("numpy").frombuffer(native_path(r["cameraJpeg"]).read_bytes(),dtype="uint8"),cv2.IMREAD_COLOR)
        neural=read_image(run/"neural"/r["file"]);depth=read_image(run/"depth"/r["file"],cv2.IMREAD_GRAYSCALE)
        if any(p is None for p in(camera,neural,depth)):raise ValueError("Proof input image unavailable")
        image=compose_stream(camera,neural,depth,r)if 'story'in r else compose(camera,neural,depth,r);file=f"{i:06d}.jpg"
        write_image(out/file,image,[cv2.IMWRITE_JPEG_QUALITY,95])
        rows.append({"file":file,"sourceTime":r["sourceTime"],"sourceFrame":r["sourceFrame"],"neuralFile":r["file"],"generationSeconds":r["generationSeconds"]})
    (out/"frames.json").write_text(json.dumps(rows,indent=2)+"\n")
    print(json.dumps({"proofFrames":len(rows),"out":str(out),"neuralView":"raw; no presentation overlay","clock":"generation source timestamps"}))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--run",type=Path,required=True);parser.add_argument("--out",type=Path,required=True);args=parser.parse_args();build(args.run,args.out)


if __name__=="__main__":main()
