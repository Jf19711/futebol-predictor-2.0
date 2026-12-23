import sys,collections;sys.path.insert(0,'.')
print("LAB>")
import predictor.engine as E
from predictor.competitions import load_extra,NATION_BETS
from datetime import date,timedelta
E.DAYS_AHEAD=39
x=load_extra(date(2027,1,8))
s=E.update({"bets":{"z":dict(kickoff="2026-12-21T17:00:00",result=1,odds=1.8,combo=dict(result=1))}},history_fn=lambda *a:[],games_fn=lambda *a:[],extra_fn=lambda t,log:x)
n=[b for k,b in s["bets"].items() if k!="z"]
print(collections.Counter(b["country"] for b in n))
sh=collections.Counter()
for b in sorted(n,key=lambda b:b["kickoff"]):
    sh[b["country"]]+=1
    if sh[b["country"]]<=3: print(b["kickoff"][:16],b["country"],"|",b["home"],"-",b["away"],"|",b["team_name"],b["lam"],b["fair_odds"],"| II",b["combo"]["fav"],b["combo"]["fair_odds"])
print("--- passado"); E.BANK_START_DATE="2026-11-10"
x=load_extra(date(2026,12,23)); 
s=E.update({"bets":{}},history_fn=lambda *a:[],games_fn=lambda *a:[],extra_fn=lambda t,log:x)
n=[b for b in s["bets"].values() if b["result"] is not None]; c=collections.defaultdict(lambda:[0,0,0,0])
for b in n:
    k=c[b["country"]];k[0]+=1;k[1]+=b["result"]==1;k[2]+=b["combo"]["result"]==1;k[3]+=b["result"]==-1
for k,v in c.items(): print(k,v)
print("por fechar",[(b["home"],b["away"],b["country"]) for b in s["bets"].values() if b["result"] is None and b["kickoff"]<"2026-12-23"])
for b in [b for b in n if b.get("extra_time")][:6]: print(b["home"],b["score"],b["away"],b["country"],b["team_name"],b["result"],b["combo"]["fav"],b["combo"]["result"])
print("<LAB")
