"""Export CPU H.264 proof at its recorded source timing, with inspectable receipts."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess


def export(frames,out,end=None):
    rows=json.loads((frames/"frames.json").read_text())
    if len(rows)<2:raise ValueError("Proof needs at least two source-timed frames")
    times=[r["sourceTime"]for r in rows]
    if any(b<=a for a,b in zip(times,times[1:])):raise ValueError("Proof source times must strictly increase")
    if out.exists():raise FileExistsError("Preserve the previous video; choose a new output path")
    if end is None:
        job=frames.parent/"job.json"
        end=json.loads(job.read_text())["end"]if job.exists()else times[-1]+statistics.median(b-a for a,b in zip(times,times[1:]))
    if end<=times[-1]:raise ValueError("Endpoint hold needs a later source end")
    out.parent.mkdir(parents=True,exist_ok=True);recipe=out.with_suffix(".ffconcat")
    if recipe.exists():raise FileExistsError(recipe)
    def quoted(p):return "'"+str(p.resolve()).replace("'","'\\''")+"'"
    with recipe.open("w")as f:
        f.write("ffconcat version 1.0\n")
        for i,row in enumerate(rows):
            duration=(times[i+1]if i+1<len(rows)else end)-times[i]
            f.write("file "+quoted(frames/row["file"])+"\noption framerate 1000\nduration "+f"{duration:.6f}\n")
        f.write("file "+quoted(frames/rows[-1]["file"])+"\noption framerate 1000\n")
    command=["ffmpeg","-hide_banner","-loglevel","error","-n","-f","concat","-safe","0","-i",str(recipe),
             "-an","-fps_mode","vfr","-c:v","libx264","-preset","fast","-crf","18","-pix_fmt","yuv420p", "-bf","0",
             "-video_track_timescale","1000000","-movflags","+faststart",str(out)]
    subprocess.run(command,check=True)
    subprocess.run(["ffmpeg","-v","error","-i",str(out),"-fps_mode","passthrough","-enc_time_base","1/1000000","-f","null","-"],check=True,capture_output=True)
    p=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_packets","-show_streams","-show_format","-of","json",str(out)],check=True,capture_output=True,text=True)
    probe=json.loads(p.stdout);pts=[float(p["pts_time"])for p in probe["packets"]]
    expected=[t-times[0]for t in times]+[end-times[0]]
    if len(pts)!=len(expected)or any(abs(a-b)>.002 for a,b in zip(pts,expected)):
        raise AssertionError("Encoded proof frames no longer match source timing")
    if any(b<=a for a,b in zip(pts,pts[1:])):raise AssertionError("Proof timestamps are not monotonic")
    digest=hashlib.sha256()
    with out.open("rb")as f:
        for block in iter(lambda:f.read(1024*1024),b""):digest.update(block)
    receipt={"video":str(out),"sha256":digest.hexdigest(),"sourceOrigin":times[0],"sourceEnd":end,
        "uniqueNeuralFrames":len(rows),"endpointHoldDuplicate":True,
        "actualNeuralSourceCadenceHz":(len(rows)-1)/(times[-1]-times[0]),
        "maximumTimestampErrorSeconds":max(abs(a-b)for a,b in zip(pts,expected)),
        "fullDecode":"passed","clock":"offline source-time proof; no live latency claim",
        "stream":probe["streams"][0],"format":probe["format"],"command":command}
    out.with_suffix(".json").write_text(json.dumps(receipt,indent=2)+"\n");print(json.dumps({k:v for k,v in receipt.items()if k not in("stream","format","command")}))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--frames",type=Path,required=True);parser.add_argument("--out",type=Path,required=True);parser.add_argument("--end",type=float);args=parser.parse_args();export(args.frames,args.out,args.end)


if __name__=="__main__":main()
