"""CPU qualification through the public observation/tracker path on saved inputs."""
import argparse
import json
import math
from pathlib import Path
import time

from .recording import Recording
from .tracking import Tracker


def qualify(manifest):
    results=[]
    for entry in json.loads(Path(manifest).read_text()):
        window=entry.get("source_window_seconds")or(0,None)
        size=entry["probe"]["streams"][0]
        tracker=Tracker();count=0;counts={};resets=0;first=last=None;started=time.perf_counter()
        for sample in Recording(entry["source"],*window).samples():
            result=tracker.update(sample.observation(size["width"],size["height"]));count+=1
            first=sample.time if first is None else first;last=sample.time
            for key,value in result.availability.items():
                if type(value)is int:counts[key]=counts.get(key,0)+int(value>0)
            for points in (result.pose,result.face,result.world,*(h.points for h in result.hands)):
                for p in points:
                    if p is None:continue
                    if not all(math.isfinite(x)for x in(p.x,p.y,p.vx,p.vy)):
                        raise AssertionError("Nonfinite filtered render input")
            for points in (result.pose,result.face,*(h.points for h in result.hands)):
                if any(p is not None and not(0<=p.x<=1 and 0<=p.y<=1)for p in points):
                    raise AssertionError("Filtered image coordinate escaped convex bounds")
            if any(v["value"]is not None and not math.isfinite(v["value"])for v in result.features.values()):
                raise AssertionError("Nonfinite derived feature")
            resets+=sum(h.trajectory_reset for h in result.hands)
        r={"clip":entry["file"],"rows":count,"sourceInterval":[first,last],"observedRegionRows":counts,
           "newHandTrajectories":resets,"remainingPointFilters":len(tracker.filters),
           "finiteAndImageBounded":True,"wallSeconds":time.perf_counter()-started,
           "modelsRun":False,"scope":"recorded landmarks through actual protocol; not visual/model validation"}
        results.append(r);print(json.dumps(r),flush=True)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--manifest",type=Path,default=Path("videos/MANIFEST.json"));parser.add_argument("--out",type=Path,required=True);args=parser.parse_args()
    if args.out.exists():raise FileExistsError("Choose a new qualification receipt")
    results=qualify(args.manifest);args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(results,indent=2)+"\n")


if __name__=="__main__":main()
