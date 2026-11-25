#!/usr/bin/env python3
"""Read-only access to indexed GitHub assets. No source-site scraping or decryption."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

CATALOG=Path(__file__).resolve().parents[1]/"config/data_catalog.json"

def load_catalog():
    d=json.loads(CATALOG.read_text(encoding="utf-8"))
    items={x["id"]:x for x in d["datasets"]}
    if len(items)!=len(d["datasets"]):raise ValueError("Duplicate catalog IDs")
    return d,items

def api_url(item,relative=""):
    p=PurePosixPath(relative)
    if p.is_absolute() or ".." in p.parts or "\\" in relative:
        raise ValueError("Use a relative path inside the dataset")
    path=item["path"]+("/"+relative if relative else "")
    return "https://api.github.com/repos/"+item["repository"]+"/contents/"+quote(path,safe="/")+"?"+urlencode({"ref":item["ref"]})

def read_metadata(item,relative=""):
    req=Request(api_url(item,relative),headers={"User-Agent":"keirin-data-hub-catalog","Accept":"application/vnd.github+json"})
    token=os.environ.get("GITHUB_TOKEN")
    if token:req.add_header("Authorization","Bearer "+token)
    with urlopen(req,timeout=45) as response:return json.load(response)

def fetch(item,name,out):
    if not name or not PurePosixPath(name).name:raise ValueError("Specify a file")
    meta=read_metadata(item,name)
    if not isinstance(meta,dict) or meta.get("type")!="file":raise ValueError("Not a verified file")
    if meta.get("path")!=item["path"]+"/"+name:raise ValueError("Unexpected source path")
    url=meta.get("download_url")
    if not url or urlparse(url).scheme!="https" or urlparse(url).hostname!="raw.githubusercontent.com":
        raise ValueError("Unexpected GitHub download URL")
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    dest=out/PurePosixPath(name).name
    if dest.exists():raise FileExistsError(str(dest))
    temp=dest.with_name(dest.name+".part")
    with urlopen(Request(url,headers={"User-Agent":"keirin-data-hub-catalog"}),timeout=120) as response:
        try:
            with temp.open("xb") as f:shutil.copyfileobj(response,f)
            if temp.stat().st_size!=meta.get("size"):raise ValueError("Downloaded file size differs from GitHub metadata")
            import hashlib
            h=hashlib.sha1()
            h.update(("blob "+str(temp.stat().st_size)).encode()+bytes([0]))
            with temp.open("rb") as f:
                for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
            if h.hexdigest()!=meta.get("sha"):raise ValueError("Git blob SHA-1 mismatch")
            # Exclusive destination creation, never overwrite an existing file.
            with dest.open("xb") as target:
                with temp.open("rb") as source:shutil.copyfileobj(source,target)
        finally:temp.unlink(missing_ok=True)
    return dest

def main():
    d,items=load_catalog()
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    li=sub.add_parser("list");li.add_argument("--status",choices=["ready","encrypted","source","reference"])
    for name in ("show","files","fetch"):
        a=sub.add_parser(name);a.add_argument("id",choices=sorted(items))
        if name=="files":a.add_argument("relative",nargs="?",default="")
        if name=="fetch":a.add_argument("file");a.add_argument("--out",default="./local_data")
    a=sub.add_parser("check");a.add_argument("--live",action="store_true",help="Verify each indexed root via GitHub; no downloads")
    args=p.parse_args()
    if args.cmd=="list":
        print("Snapshot:",d["snapshot_jst"])
        for x in items.values():
            if args.status and x["status"]!=args.status:continue
            print(x["id"],x["status"],x["race_count"] if x["race_count"] is not None else "unverified",x["period"],x["title"],sep="\t")
        return
    if args.cmd=="check":
        for x in items.values():
            assert x["status"] in ("ready","encrypted","source","reference")
            assert x["ref"] and x["path"] and x["repository"]
            assert x["race_count"] is None or x["race_count"]>=0
            if args.live:
                obj=read_metadata(x)
                if not isinstance(obj,(list,dict)):raise ValueError("Invalid metadata response")
        print("CATALOG_OK",len(items),"live roots checked" if args.live else "offline schema check only")
        return
    x=items[args.id]
    if args.cmd=="show":print(json.dumps(x,ensure_ascii=False,indent=2))
    elif args.cmd=="files":
        obj=read_metadata(x,args.relative)
        if not isinstance(obj,list):obj=[obj]
        for f in obj:print(f["type"],f["size"],f["path"],sep="\t")
    else:print(fetch(x,args.file,args.out))

if __name__=="__main__":main()
