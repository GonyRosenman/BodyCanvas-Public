"""Local-only asset preparation and integrity, never model downloads or imports."""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open("rb")as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()


def weight_manifest(cache):
    from ._chamber.gpu.vendor.eager_ops import required_files,snapshot_relative,spec
    root=Path(cache);files={}
    for repo in (spec.BASE_MODEL,spec.VAE_MODEL,*spec.CONTROLNETS.values(),spec.DEPTH_MODEL):
        snapshot=root/snapshot_relative(repo);names=set(required_files(repo))
        scopes={Path(n).parts[0]for n in names}if repo==spec.BASE_MODEL else {"."}
        for scope in scopes:
            names.update(p.relative_to(snapshot).as_posix()for p in(snapshot/scope).rglob("*")
                         if p.is_file()and p.suffix in (".json",".txt"))
        for name in sorted(names):
            p=snapshot/name
            if not p.resolve(strict=True).is_relative_to(root.resolve()):
                raise ValueError("Local asset escaped its selected cache")
            files[(snapshot_relative(repo)/name).as_posix()]={"bytes":p.stat().st_size,"sha256":sha(p)}
    return {"schema":"chamber.local-model-files/1","files":files}


def verify_engines(spec):
    """Existing Chamber integrity contract, retained before deserialization."""
    value=json.loads(spec.engine_manifest_path().read_text())
    for key,want in (("arch",spec.gpu_arch()),("tensorrt",spec.trt_version()),("canvas",f"{spec.WIDTH}x{spec.HEIGHT}")):
        if value.get(key)!=want:
            raise RuntimeError("Engine/runtime mismatch: "+key)
    for name,declaration in spec.ENGINES.items():
        p=spec.engine_path(name);item=value.get("engines",{}).get(name,{})
        expected={"file":p.name,"fingerprint":declaration.fingerprint(),"source_model":declaration.source_model,
                  "source_revision":spec.pinned_revision(declaration.source_model),"build_revision":spec.BUILD_REVISION}
        if any(item.get(k)!=v for k,v in expected.items())or not p.is_file()or item.get("bytes")!=p.stat().st_size or item.get("sha256")!=sha(p):
            raise RuntimeError("Engine identity/bytes differ: "+name)
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--cache",required=True);parser.add_argument("--out",type=Path,required=True);args=parser.parse_args()
    if args.out.exists():raise FileExistsError("Preserve the previous asset receipt; choose a new output path")
    result=weight_manifest(args.cache);args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"files":len(result["files"]),"bytes":sum(x["bytes"]for x in result["files"].values()),"output":str(args.out),"modelsLoaded":False}))


if __name__=="__main__":main()
