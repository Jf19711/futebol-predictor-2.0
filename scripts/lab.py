import sys,time,collections,os;sys.path.insert(0,'.')
print("LAB>")
import predictor.engine as E
from predictor.competitions import load_extra
from datetime import date
t=time.time();st=E.load(E.Path("docs/data/bets.json"));old={k:dict(v) for k,v in st["bets"].items()}
s=E.update(st,extra_fn=load_extra);print("normal",round(time.time()-t),"s",len(s["bets"]),s["bank"]["balance"],{k:v for k,v in s["bets"].items()}=={**old})
t=time.time();E.DAYS_AHEAD=18;s=E.update(st,extra_fn=load_extra);print("18 dias",round(time.time()-t),"s cache",os.path.getsize("cache/espn.json.gz"))
n=[b for b in s["bets"].values() if b["result"] is None]
print(collections.Counter(b["country"] for b in n));print(sorted(collections.Counter(b["kickoff"][:10] for b in n).items()))
sh=collections.Counter()
for b in sorted(n,key=lambda b:b["kickoff"]):
    sh[b["country"]]+=1
    if sh[b["country"]]<=3: print(b["kickoff"][:16],b["country"],"|",b["home"],"-",b["away"],"|",b["team_name"],b["lam"],b["fair_odds"],"| II",b["combo"]["fav"],b["combo"]["fair_odds"])
print("<LAB")
