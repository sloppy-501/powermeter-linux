"""Creates a sample database and status file: demo.py DIRECTORY. Start the window with STROM_DB and STROM_STATUS, see "make demo"."""
import sys, sqlite3, time, json, os, random
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../package/usr/lib/powermeter")); sys.dont_write_bytecode=True
import collector as C
d=sys.argv[1]; os.makedirs(d,exist_ok=True); random.seed(3)
p=d+'/verbrauch.db'
if os.path.exists(p): os.remove(p)
db=sqlite3.connect(p); db.executescript(C.SCHEMA)
A={'Firefox':(3.4,1.5,.3,.2,0,0),'VLC':(.9,.8,.1,.1,0,0),'Cinnamon':(.8,.9,.1,0,0,0),'Nextcloud':(.6,0,.1,.5,0,0),'Thunderbird':(.4,.1,.1,.1,0,0),
'GIMP':(.2,.1,.05,0,0,0),'Systemdienste':(.7,0,.1,.1,0,0),'Transmission':(.1,.02,.01,.02,0,0),'Rhythmbox':(.08,.03,.01,.02,0,0),'Terminal':(.03,.01,.01,0,0,0),'Ohne App':(1,.3,.6,1.2,8.6,2.6,.8)}
now=time.time(); start=now-10200
for k in list(range(34))+[-300-i for i in range(40)]+[-700-i for i in range(60)]:
    ts=int((start+k*300)//300*300); f=random.uniform(.7,1.5)/34; t=0
    for a,v in A.items():
        g=f*(random.uniform(.3,1.7) if a!='Ohne App' else 1)
        for h,x in enumerate(v):
            if x: db.execute('INSERT OR REPLACE INTO energy VALUES(?,?,?,?)',(ts,a,h,x*g*3600)); t+=x*g*3600
    db.execute('INSERT OR REPLACE INTO total VALUES(?,?,?)',(ts,t,300))
# Akkustand und Schlafphasen der letzten Woche
def path(points,ac=0):
    for (a,p),(b,q) in zip(points,points[1:]):
        for t in range(int(a),int(b),300): db.execute('INSERT OR REPLACE INTO battery VALUES(?,?,?,?)',(t,p+(q-p)*(t-a)/(b-a),.56*(p+(q-p)*(t-a)/(b-a)),ac))
        db.execute('INSERT OR REPLACE INTO battery VALUES(?,?,?,?)',(int(b),q,.56*q,ac))
def sleep(a,b,kind): db.execute('INSERT INTO sleep VALUES(?,?,?)',(int(a),int(b),kind)); db.execute('DELETE FROM battery WHERE ts>? AND ts<?',(int(a),int(b)))
for k in range(7):
    h=lambda x: now-k*86400-(24-x)*3600
    path([(h(0),82-k),(h(2.5),63),(h(3),58),(h(3.7),56.9),(h(6.2),38)]); path([(h(6.21),38),(h(7),60),(h(8.6),95)],1); path([(h(8.61),95),(h(11.2),75),(h(19.3),71.6-k%3),(h(20.5),64),(h(23.99),45)] if k==0 else [(h(8.61),95),(h(11.2),75),(h(19.3),71.6-k%3),(h(20.5),64),(h(22.4),52)])
    if k: path([(h(22.41),52),(h(24),83-k)],1)
    sleep(h(11.2),h(13.2),'suspend'); sleep(h(13.2)+3,h(19.3),'hibernate')
    db.execute('DELETE FROM battery WHERE ts>? AND ts<?',(int(h(11.2)),int(h(19.3))))
    if k%2==0: sleep(h(3),h(3.7),'suspend')
db.commit()
json.dump({"time":now+3600,"on_battery":True,"battery":{"status":"Discharging","watt":8.2,"now":25.2,"full":56,"percent":45},"avg_watt":9.6,"last_full":start,"nvidia":"suspended","rapl":["package-0"],"measured":["wlan","display","tastatur"],"live":{"rows":[[a,h,x*100] for a,v in A.items() for h,x in enumerate(v) if x],"bars":[[i*10,g*sum(map(sum,A.values()))*3.3,10,[[a,h,x*3.3*g] for a,v in A.items() for h,x in enumerate(v) if x]] for i in range(30) for g in [random.uniform(.8,1.25)]]}},open(d+'/status.json','w'))
