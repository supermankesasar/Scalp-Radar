"""Compare saved office/home replay rows with identical configuration keys."""
import csv
from pathlib import Path
import json

def compare(folder):
    def read(name):
        with (folder/name).open(encoding="utf8",newline="") as f:
            result={}
            for r in csv.DictReader(f):
                k=tuple(r[x] for x in ("rule","direction","horizon","exitPolicy"))
                if k in result:raise ValueError("duplicate configuration")
                result[k]=r
            return result
    a,b=read("office-dec19.csv"),read("home-dec20.csv")
    keys=a.keys() & b.keys()
    out={"shared":len(keys)}
    for n in (1,30,100):
        eligible=[k for k in keys if all(int(m[k]["exTop3N"])>=n and m[k]["exTop3Net020"] for m in (a,b))]
        pos=[{k for k in eligible if float(m[k]["exTop3Net020"])>0} for m in (a,b)]
        out[str(n)]=dict(eligible=len(eligible),office=len(pos[0]),home=len(pos[1]),both=sorted(pos[0]&pos[1]))
    return out

if __name__=="__main__":
    print(json.dumps(compare(Path(__file__).parent/"results"/"gemini-round6-2026-12-20"),indent=2))
