"""Things that go wrong in real life, run straight against the built file."""
import importlib.util, os, re, sys, tempfile, time, random, json
os.environ["KHARCHA_HOME"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("k", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "kharcha.py")); k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
from datetime import datetime, timedelta
from email.message import EmailMessage
k.init(); con = k.db(); bad = []
def ck(n, c, x=""):
    print(("ok   " if c else "GAP  ") + n, "" if c else x); bad.append(n) if not c else None
Y = datetime.now().replace(day=2, hour=14, minute=40, second=0, microsecond=0); D = Y.strftime("%d-%m-%Y"); n = [0]
def hs(amt, to, i=None):
    n[0] += 1
    s, o = k.read_alert("HSBC", "a", "INR %s has been debited from your account XXXXXX2044 on %s for UPI payment to %s. UPI Ref 7000000%05d." % (amt, D, to, n[0]), Y)
    t = k.add_txn(con, o, "s%d" % n[0], "gmail", "a@gmail.com"); return dict(con.execute("select * from txns where id=?", (t,)).fetchone())
def sp(i): return {r["person"]: r["amount"] for r in con.execute("select * from splits where txn=?", (i,))}
k.putset(con, "fixed", [dict(payee="Devika Nair Menon", category="Rent", day=1, amount=2800000, skip=[], ends="2345")])
r = hs("28,000.00", "DEVIKA NAIR MENON")
con.execute("insert into people values('R',1)")
class H(k.Handler):
    def __init__(self): pass
h = H(); h.p_house_shares(con, {"shares": {"*": {"R": 50}}})
ck("shares entered after Gmail still split the rent", sp(r["id"]) == {"R": 1400000}, sp(r["id"]))
x = hs("600.00", "DEVIKA NAIR MENON"); ck("small payment to landlord is not called rent", x["category"] != "Rent", x["category"])
k.putset(con, "own", {"names": [], "upis": [], "last4": []}); hs("10.00", "SOME ONE")
x = hs("300.00", "9811112044@ybl"); ck("friend's phone ending like my account is not 'own transfer'", x["kind"] == "expense", x["why"])
def mail(**p):
    m = EmailMessage(); m["From"] = "HSBC <hsbc@mail.hsbc.co.in>"; m["Subject"] = p.get("s", "x"); m["Message-ID"] = "<%s>" % random.random(); m["Date"] = p.get("d", Y.astimezone().strftime("%a, %d %b %Y %H:%M:%S %z"))
    m.set_content(p.get("t", "hi")); 
    if p.get("h"): m.add_alternative(p["h"], subtype="html")
    return m.as_bytes()
k.take_mail(con, mail(h="<p>New wording: INR 555.00 was paid from your account</p>", t="Please view this mail in a browser"))
ck("mail readable only in one of its two copies is kept", con.execute("select count(*) from look").fetchone()[0] == 1)
for name, raw in [("empty", b""), ("junk", bytes(random.Random(1).randrange(256) for _ in range(3000))), ("bad charset", mail(t="Rs 5").replace(b"utf-8", b"x-nope")), ("no date", re.sub(rb"Date: .*", b"Date: yesterday-ish", mail())), ("year 0", re.sub(rb"Date: .*", b"Date: Mon, 00 Foo 0000 99:99:99 +9999", mail())), ("cut short", mail(h="<p>INR 5" * 500)[:900])]:
    try: k.take_mail(con, raw); ck("survives mail: " + name, True)
    except Exception as e: ck("survives mail: " + name, False, repr(e))
con.commit()
real = k.sync_account; con.execute("insert into accounts(email,added,backfill) values('a@gmail.com','2026-01-01T00:00:00',30)"); con.commit()
def boom(a): raise RuntimeError("surprise")
k.sync_account = boom
try: r = k.sync_all(); ck("one surprise does not stop background sync", bool(r.get("errors")))
except Exception as e: ck("one surprise does not stop background sync", False, repr(e))
ck("sync can run again after a surprise", k.sync_lock.acquire(blocking=False)); 
# totals must agree whatever is thrown in
rnd = random.Random(3); names = ["SWIGGY", "SUNITA DEVI", "CRED", "GROWW", "BESCOM", "RAMU", "BAJAJ FINANCE", "AMAZON"]
for i in range(6000):
    ts = Y - timedelta(days=rnd.randint(0, 300)); p = rnd.randint(100, 900000); s, o = k.read_alert("HSBC", "a", "INR %.2f has been debited from your account XX2044 on %s for UPI payment to %s. UPI Ref 8%011d." % (p / 100, ts.strftime("%d-%m-%Y"), rnd.choice(names), i), ts); k.add_txn(con, o, "b%d" % i, "gmail", "a@gmail.com")
con.commit(); m = Y.strftime("%Y-%m"); t0 = time.time(); s = k.summary(con, m); k.state(con); k.tag_list(con); k.balances(con); t1 = time.time() - t0
raw = con.execute("select sum(amount) from txns where kind='expense' and substr(ts,1,7)=?", (m,)).fetchone()[0]
ck("total = categories = who for = raw Spending", s["mine"] == sum(s["by_category"].values()) == sum(s["by_purpose"].values()) and s["paid"] == raw == s["mine"] + s["others"], (s["mine"], s["paid"], raw))
ck("6,000 payments open quickly (%.1fs)" % t1, t1 < 2.5); t0 = time.time(); k.reclassify(con); t2 = time.time() - t0; ck("re-sorting is quick (%.1fs)" % t2, t2 < 5)
b4 = [tuple(r) for r in con.execute("select id,kind,category,purpose,status,why from txns order by id")]; k.reclassify(con)
ck("re-sorting twice changes nothing", b4 == [tuple(r) for r in con.execute("select id,kind,category,purpose,status,why from txns order by id")])
print("problems:", len(bad))
sys.exit(bool(bad))
