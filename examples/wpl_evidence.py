"""Independent WPL archive checks against the catalog and strategic gold."""
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from cricsheet_lakehouse.discover import sources
from cricsheet_lakehouse import league_desk as desk
from cricsheet_lakehouse.strategic_projects import WPL
from examples.validate_deliveries import score,verify

PHASES=("powerplay","middle","death")

def require(ok,message):
 if not ok: raise ValueError(message)

def group(rows,*fields):
 result=defaultdict(list)
 for r in rows:
  key=tuple(r[k] for k in fields)
  result[key[0] if len(fields)==1 else key].append(r)
 return result

def standings(matches):
 cards=[]
 for pair in group(matches,"match_id").values():
  a,b=sorted(pair,key=lambda x:x["innings"])
  cards.append(dict(status="final",method="standard",winner=a["winner"],innings=[dict(team=r["team"],runs=r["runs_for"],balls=r["quota_balls"],wickets=r["wickets_lost"]) for r in (a,b)]))
 table=desk.standard_table(dict(standard_table=dict(legal_balls=120,win_points=2),matches=cards))
 return [dict(rank=i,team=t,games=g,wins=w,points=p,nrr=round(n,3)) for i,(t,g,w,p,n) in enumerate(table,1)]

def audit(root,db,cat,allowed=()):
 def read(t):
  return [dict(r) for r in db.execute("select * from "+t+" where competition=? order by date,match_id",[WPL]) if r["date"]<"2027" or r["match_id"] in allowed]
 db.row_factory=sqlite3.Row
 games={r["match_id"]:r for r in read("mart_matches")}
 teams=group(read("gold_team_match_outcome"),"match_id")
 phases=group(read("gold_team_match_phase"),"match_id","innings","phase")
 players=read("gold_player_match_phase")
 individuals=group(players,"match_id","innings","player_id","phase")
 opens=group(read("gold_opening_pair_performance"),"match_id","innings")
 checks=Counter()
 duels=defaultdict(Counter)
 archives=sorted((root/"landing").glob("*/source.zip"),key=lambda p:-p.stat().st_size)
 require(len({desk.identity(dict(date=g["date"],teams=[g["team1"],g["team2"]])) for g in games.values()})==len(games),"duplicate fixture")
 for mid,doc in sources({k:v["sha256"] for k,v in games.items()},archives):
  g=games[mid]
  err=verify(cat,mid,doc,{},checks)
  require(not err,(mid,err))
  info=doc["info"]
  people=info["registry"]["people"]
  g["revision"]=doc["meta"]["revision"]
  aliases={g["raw_team1"]:g["team1"],g["raw_team2"]:g["team2"]}
  outcome=info["outcome"]
  require(g["winner"]==aliases.get(outcome.get("winner") or outcome.get("eliminator")),(mid,"winner"))
  if not g["is_standard"] or g["method"] or not g["winner"] or g["scheduled_overs"]!=20:
   require(g["year"]>=2027,(mid,"historical scope"))
   checks["excluded"]+=1
   continue
  require(len(teams[mid])==2,(mid,"team rows"))
  for r in teams[mid]:
   n=r["innings"]
   inn=doc["innings"][n-1]
   require(aliases[inn["team"]]==r["team"],mid)
   totals,bat,bowl,pairs,stands,progress=score(inn)
   require(totals==(r["runs_for"],r["wickets_lost"],r["legal_balls_faced"]),(mid,"innings"))
   require([p[0] for p in progress]==list(range(1,len(progress)+1)),(mid,"overs"))
   retired={w["player_out"] for o in inn["overs"] for e in o["deliveries"] for w in e.get("wickets",[]) if w["kind"]=="retired hurt"}
   chase=n==2 and totals[0]>r["runs_against"]
   exhausted=totals[1]+len(retired)==10 and not chase
   require(totals[2]==120 or exhausted or chase,(mid,"incomplete"))
   r["quota_balls"]=120 if exhausted else totals[2]
   op,=opens[mid,n]
   if (op["stand_runs"],op["stand_legal_balls"])!=tuple(stands[0][1:]):
    require(retired,(mid,"opening"))
    checks["retirement_adjustments"]+=1
   r.update(winner=g["winner"],win=int(g["winner"]==r["team"]),year=g["year"],opening=stands[0][1],openers=" / ".join(sorted(people[s] for s in stands[0][0])),opener_runs=sum(bat[s]["runs"] for s in stands[0][0]),bat_runs=sum(b["runs"] for b in bat.values()),dots=0,sixes=0,fours=0)
   if totals[2]<120 and chase: checks["early_chases"]+=1
   for (a,b),counts in pairs.items():
    d=duels[people[a],people[b],mid]
    d.update(counts)
   for phase,start,end,prefix in zip(PHASES,(0,6,15),(6,15,20),("pp","mid","death")):
    overs=inn["overs"][start:end]
    if not overs: continue
    p,=phases[mid,n,phase]
    if not start: require(p["official_pp_overs"] in (None,6),(mid,"powerplay"))
    (runs,wk,balls),hit,send,*_=score({"overs":overs})
    require((runs,wk,balls)==(p["runs"],p["wickets"],p["legal_balls"])==(r[prefix+"_bat_runs"],r[prefix+"_bat_wkts"],r[prefix+"_bat_balls"]),(mid,phase))
    for stats,columns,keys in [(hit,("bat_runs","bat_balls","bat_outs"),("runs","balls","out")),(send,("bowl_runs","bowl_legal_balls","bowl_wickets"),("charge","legal","wickets"))]:
     for name,counts in stats.items():
      rows=individuals[mid,n,people[name],phase]
      require([sum(z[k] for z in rows) for k in columns]==[counts[k] for k in keys],(mid,phase,name,counts,rows))
    for key in ("fours","sixes","dots"):
     value=sum(x[key] for x in hit.values()) if key!="dots" else sum(e["runs"]["total"]==0 for o in overs for e in o["deliveries"])
     require(value==p[key],(mid,phase,key,value,p[key]))
     r[key]+=value
    checks["phases"]+=1
   checks["innings"]+=1
  for a,b in (teams[mid],teams[mid][::-1]):
   for prefix in ("pp","mid","death"):
    for k in ("runs","balls","wkts"):
     require(a[prefix+"_bat_"+k]==b[prefix+"_bowl_"+k],(mid,prefix,k))
  checks["matches"]+=1
 ok={m for m,rs in teams.items() if rs and "win" in rs[0]}
 rows=[r for m in ok for r in teams[m]]
 rows.sort(key=lambda x:(x["date"],x["match_id"],x["innings"]))
 return list(games.values()),rows,[r for r in players if r["match_id"] in ok],[dict(batter=a,bowler=b,match_id=m,**v) for (a,b,m),v in duels.items()],checks

if __name__=="__main__":
 from pathlib import Path
 root=Path("data")
 with closing(sqlite3.connect("data/wpl-2027/wpl.sqlite")) as db, closing(sqlite3.connect("file:data/analytics.sqlite?mode=ro",uri=True)) as cat:
  games,rows,players,duels,checks=audit(root,db,cat)
  print(checks)
  for year,rs in group(rows,"year").items():print(year,standings([r for r in rs if r["stage_group"]=="group"]))
