"""Read original capture rows and exact same-frame JPEGs without changing sources."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import hashlib
from bisect import bisect_right

from .protocol import Observation

TIME = re.compile(r'"t_perf":\s*([0-9.eE+-]+)')


def native_path(value):
    value=str(value)
    if os.name=="nt":
        # argparse(type=Path) has already changed /home/... into \home\...
        # on Windows. Normalize before recognizing the WSL path aliases.
        value=value.replace('\\','/')
        if value.startswith("/mnt/") and len(value)>7 and value[6]=="/":
            return Path(value[5].upper()+":/"+value[7:])
        if value.startswith("/home/"):
            return Path("//wsl.localhost/"+os.environ.get("BODYCANVAS_WSL_DISTRO","Ubuntu-24.04")+value)
    return Path(value)


@dataclass(frozen=True)
class Sample:
    root: Path
    record: dict
    camera_file: Path | None = None
    camera_time: float | None = None
    camera_frame: int | None = None

    @property
    def time(self):return self.record["t_perf"]

    @property
    def jpeg(self):return self.camera_file or self.root/"frames"/f"{self.record['frame']:08d}.jpg"

    def camera(self):
        import cv2
        import numpy as np
        image=cv2.imdecode(np.frombuffer(self.jpeg.read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
        if image is None:raise ValueError("Could not decode original capture JPEG: "+str(self.jpeg))
        return image

    def observation(self,width,height):
        return Observation.from_record(self.record,width=width,height=height,source=str(self.root))


class Recording:
    def __init__(self,path,start=0,end=None,index_path=None,camera_index=None):
        self.root=native_path(path)
        if self.root.is_file():self.root=self.root.parent
        self.start,self.end=start,end
        self.camera_rows=None
        if camera_index:
            self.camera_rows=json.loads(native_path(camera_index).read_text())['frames']
            self.camera_times=[r['sourceTime']for r in self.camera_rows]
        self.rows_path=self.root/"landmarks.jsonl"
        if index_path is not None:
            index=native_path(index_path);meta=json.loads(index.with_suffix(".json").read_text())
            if native_path(meta["sourceRoot"]).resolve()!=self.root.resolve()or meta["start"]>start or end is None or meta["end"]<end:
                raise ValueError("Prepared rows do not describe this source/window")
            if hashlib.sha256(index.read_bytes()).hexdigest()!=meta["sha256"]:
                raise ValueError("Prepared input rows changed")
            self.rows_path=index

    def samples(self):
        with self.rows_path.open(encoding="utf-8")as stream:
            for line in stream:
                match=TIME.search(line[:256])
                if match is None:raise ValueError("Recording row has no source timestamp")
                t=float(match[1])
                if t<self.start:continue
                if self.end is not None and t>=self.end:break
                record=json.loads(line)
                if self.camera_rows is None:yield Sample(self.root,record)
                else:
                    i=bisect_right(self.camera_times,t)-1
                    if i<0:continue
                    camera=self.camera_rows[i]
                    yield Sample(self.root,record,native_path(camera['file']),camera['sourceTime'],camera['videoFrame'])


def prepare_index(path,start,end,out):
    """Select rows before GPU admission; camera files stay at their original root."""
    if out.exists():raise FileExistsError(out)
    recording=Recording(path,start,end);count=0;first=last=None;digest=hashlib.sha256()
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("wb")as stream:
        for sample in recording.samples():
            data=(json.dumps(sample.record,separators=(",",":"))+"\n").encode()
            stream.write(data);digest.update(data);count+=1;first=sample.record["frame"]if first is None else first;last=sample.record["frame"]
    if not count:raise ValueError("No recorded observations in the requested window")
    meta={"sourceRoot":str(recording.root.resolve()),"start":start,"end":end,"rows":count,
          "firstFrame":first,"lastFrame":last,"sha256":digest.hexdigest(),
          "cameraMeaning":"original source frame-number JPEG; no image copied or recaptured"}
    out.with_suffix(".json").write_text(json.dumps(meta,indent=2)+"\n")
    return meta
