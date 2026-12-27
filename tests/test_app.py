"""End-to-end test: a pretend Gmail server, the real app, real HTTP calls."""
import http.client, json, os, re, socketserver, subprocess, sys, tempfile, threading, time
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

APP = str(Path(__file__).resolve().parent.parent / "kharcha.py")
NOW = datetime.now().replace(microsecond=0)
D = NOW - timedelta(days=1)
d, t = D.strftime("%d-%m-%Y"), D.strftime("%H:%M:%S")


def mail(i, frm, subj, body, html=False, auth="mx.google.com; dmarc=pass"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = frm, "me@gmail.com", subj, "<m%s@x>" % i
    m["Date"] = D.astimezone().strftime("%a, %d %b %Y %H:%M:%S %z")
    m["Authentication-Results"] = auth
    if html:
        m.set_content("Please view in HTML")
        m.add_alternative("<html><body>%s</body></html>" % body, subtype="html")
    else:
        m.set_content(body)
    return m.as_bytes()


UPI = "Rs.%s has been debited from account **7788 to VPA %s on %s. Your UPI transaction reference number is %s."
BOX = [
    mail(1, "HDFC Bank <alerts@hdfcbank.bank.in>", "UPI txn", "<p>" + UPI % ("4000.00", "landlord@okaxis SURESH REDDY", d, "632415987001") + "</p>", True),
    mail(2, "HDFC Bank <alerts@hdfcbank.bank.in>", "UPI txn again", UPI % ("4000.00", "landlord@okaxis SURESH REDDY", d, "632415987001")),
    mail(3, "Axis <alerts@axis.bank.in>", "Spent", "Transaction Amount: INR 600 Merchant Name: BLINKIT Axis Bank Credit Card No. XX4567 Date & Time: %s, %s IST Available" % (d, t)),
    mail(4, "Axis <alerts@axis.bank.in>", "Bill", "Payment of INR 9,000.00 has been received towards your Axis Bank Credit Card XX4567 on %s." % d),
    mail(5, "HSBC <hsbc@mail.hsbc.co.in>", "New layout", "Hello, a debit happened: INR 777.00 was paid from your account 123456789012 to someone."),
    mail(6, "Fake <alerts@hdfcbank-secure.com>", "UPI", UPI % ("99999.00", "x@y X", d, "111111111111")),
    mail(7, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("88888.00", "x@y X", d, "222222222222"), auth="mx.google.com; dmarc=fail"),
    mail(8, "HDFC Bank <alerts@hdfcbank.net>", "OTP", "482913 is your OTP for a transaction of Rs. 4,999.00 at FLIPKART"),
    mail(9, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("250.00", "evil@ybl <img src=x onerror=alert(1)>", d, "632415987333")),
]
LOG = []


class Imap(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda s: self.wfile.write(s if isinstance(s, bytes) else s.encode())
        w("* OK ready\r\n")
        for line in self.rfile:
            s = line.decode().strip()
            tag, _, rest = s.partition(" ")
            up = rest.upper()
            LOG.append(re.sub(r"^LOGIN.*", "LOGIN", rest))
            if up.startswith("CAPABILITY"): w("* CAPABILITY IMAP4rev1 X-GM-EXT-1\r\n")
            elif up.startswith("LOGIN") and "abcdefghijklmnop" not in rest:
                w("%s NO bad\r\n" % tag); continue
            elif up.startswith("LIST"): w('* LIST (\\HasNoChildren) "/" "INBOX"\r\n* LIST (\\All \\HasNoChildren) "/" "[Gmail]/All Mail"\r\n')
            elif up.startswith("EXAMINE"): w("* %d EXISTS\r\n" % len(BOX))
            elif up.startswith("UID SEARCH"): w("* SEARCH %s\r\n" % " ".join(str(i + 1) for i in range(len(BOX))))
            elif up.startswith("UID FETCH"):
                for i in rest.split()[2].split(","):
                    b = BOX[int(i) - 1]
                    w("* %s FETCH (UID %s BODY[]<0> {%d}\r\n" % (i, i, len(b))); w(b); w(")\r\n")
            elif up.startswith("LOGOUT"): w("* BYE\r\n%s OK\r\n" % tag); return
            w("%s OK done\r\n" % tag)


socketserver.ThreadingTCPServer.allow_reuse_address = True
srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Imap)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
home = tempfile.mkdtemp()
conf = home + "/claude.json"
Path(conf).write_text('{"mcpServers":{"other":{"command":"x"}},"keep":1}')
env = dict(os.environ, KHARCHA_HOME=home + "/data", KHARCHA_TEST_IMAP="127.0.0.1:%d" % srv.server_address[1], KHARCHA_CLAUDE_CONFIG=conf)
app = subprocess.Popen([sys.executable, APP, "background"], env=env, stdout=subprocess.PIPE)
app.stdout.readline()
n_ok = 0


def call(path, body=None, port=8765, host="localhost", cookie=None, mark=True):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": host}
    if body is not None and mark: h["X-Kharcha"] = "1"
    if cookie: h["Cookie"] = cookie
    c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), h)
    r = c.getresponse()
    raw = r.read()
    try: j = json.loads(raw)
    except ValueError: j = raw
    return r.status, j, r.getheader("Set-Cookie")


def ok(name, cond, extra=""):
    global n_ok
    if not cond:
        app.kill(); sys.exit("FAILED: %s %s" % (name, extra))
    n_ok += 1


def wait_sync():
    for _ in range(100):
        time.sleep(.1)
        s = call("/api/state")[1]
        if not s["sync"]["running"] and s["accounts"] and s["accounts"][0]["last_sync"]: return s
    return call("/api/state")[1]


def v2():
    """Rules added in version 2."""
    G = "Rs.%s is successfully credited to your account **7788 by VPA %s on %s. Your UPI transaction reference number is %s."
    more = [UPI % ("9000", "cred.club@axisb CRED", d, "700000000001"), UPI % ("25000", "me@okicici RAO ASHA", d, "700000000002"),
            G % ("25000", "me@okaxis ASHA RAO", d, "700000000003"), UPI % ("5000", "groww.brk@validhdfc GROWW", d, "700000000004"),
            G % ("5000", "maa@oksbi SUNITA DEVI", d, "700000000005"), G % ("349", "zomato@icici ZOMATO LTD", d, "700000000006"),
            G % ("650", "priya@okaxis PRIYA S", d, "700000000007"), UPI % ("1500", "ramu@ybl RAMESH KUMAR", d, "700000000008"),
            UPI % ("420", "swiggy@icici SWIGGY", d, "700000000009"), UPI % ("7100", "x@ybl MOHAN LAL", d, "700000000010")]
    for i, b in enumerate(more): BOX.append(mail(100 + i, "HDFC Bank <alerts@hdfcbank.net>", "UPI", b))
    BOX.append(mail(130, "Axis <alerts@axis.bank.in>", "Credit", "INR 7100.00 has been credited to A/c no. XX2468 on %s at %s IST. Reference no. - IMPS/P2A/600000000004/MOHAN" % (d, t)))
    BOX.append(mail(131, "ICICI <credit_cards@icici.bank.in>", "Bill", "We have received payment of Rs 4321.5 for your ICICI Bank Credit Card Account XX 1234 by NEFT on %s." % d))
    ok("own name saved", call("/api/own", {"names": "Asha Rao", "upis": "", "last4": ""})[0] == 200)
    ok("full account numbers refused", call("/api/own", {"names": "", "upis": "", "last4": "123456789"})[0] == 400)
    call("/api/sync", {}); time.sleep(1.5)
    tg = call("/api/tag")[1]
    shops, other, inn = ({x["merchant"]: x for x in tg[k]} for k in ("shops", "other", "money_in"))
    ok("daily list has only shops", set(shops) == {"Swiggy"}, list(shops))
    ok("shop refund needs nothing", "Zomato" not in inn and "Zomato" not in shops)
    ok("people kept apart", "Ramesh Kumar" in other and "Priya S" in inn and "Sunita Devi" in inn, (list(other), list(inn)))
    ok("same amount out and in is spotted", other["Mohan Lal"].get("twin") == inn["Mohan"]["id"])
    hid = [x["why"] for x in call("/api/txns?view=hidden")[1] if x["why"]]
    ok("bill, own transfers, investment left out", sorted(hid) == ["Card bill", "Card bill", "Card bill", "Investment", "Own transfer", "Own transfer", "Refund"], hid)
    sp = call("/api/txns?view=spend")[1]
    ok("every Spending payment is in the total, nothing else is", {x["kind"] for x in sp} == {"expense"} and len(sp) == len([x for x in call("/api/txns")[1] if x["kind"] == "expense"]) and
       sum(x["mine"] for x in sp if x["ts"][:7] == d[6:] + "-" + d[3:5]) == call("/api/summary?month=" + d[6:] + "-" + d[3:5])[1]["mine"] == sum(call("/api/summary?month=" + d[6:] + "-" + d[3:5])[1]["by_category"].values()))
    ok("card with no spending mails is flagged", call("/api/summary?month=" + d[6:] + "-" + d[3:5])[1]["silent_cards"] == ["ICICI 1234"])
    r = call("/api/ignore", {"ids": [inn["Sunita Devi"]["id"]], "always": True})[1]
    BOX.append(mail(140, "HDFC Bank <alerts@hdfcbank.net>", "UPI", G % ("7000", "maa@oksbi SUNITA DEVI", d, "700000000020")))
    BOX.append(mail(141, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("10000", "maa@oksbi SUNITA DEVI", d, "700000000021")))
    call("/api/sync", {}); time.sleep(1.5)
    tg = call("/api/tag")[1]
    ok("money from her stays hidden, money to her still asks", not any(x["merchant"] == "Sunita Devi" for x in tg["money_in"]) and any(x["merchant"] == "Sunita Devi" for x in tg["other"]))
    call("/api/person", {"name": "Priya", "keep": True})
    s, j, _ = call("/api/txn", {"id": inn["Priya S"]["id"], "kind": "settlement", "person": "Priya", "splits": {}})
    ok("friend paid back", s == 200 and call("/api/people")[1]["Priya"] == -65000, j)
    ok("CSV has no bills", b"CRED" not in call("/api/export.csv")[1])
    # money in never moves the spending figure
    mm = d[6:] + "-" + d[3:5]
    a0 = call("/api/summary?month=" + mm)[1]["mine"]
    BOX.append(mail(150, "HDFC Bank <alerts@hdfcbank.net>", "UPI", G % ("90000", "maa@oksbi SUNITA DEVI", d, "700000000030")))
    BOX.append(mail(151, "HDFC Bank <alerts@hdfcbank.net>", "UPI", G % ("800", "amazon@apl AMAZON", d, "700000000031")))
    BOX.append(mail(152, "Axis <alerts@axis.bank.in>", "Debit", "your A/c no. XX2468 has been debited with INR 25000.00 on %s %s IST by PPR001234567890_EMI_05-12-. To check your balance" % (d, t)))
    BOX.append(mail(153, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("12000", "bajaj@ybl BAJAJ FINANCE LTD", d, "700000000033")))
    call("/api/sync", {}); time.sleep(1.5)
    ok("received money and EMIs leave spending alone", call("/api/summary?month=" + mm)[1]["mine"] == a0)
    ok("EMIs labelled", [x["why"] for x in call("/api/txns?view=hidden")[1]].count("Loan or EMI") == 2)
    # fixed monthly rent
    call("/api/house_shares", {"shares": {"*": {"Rohan": 50}, "Rent": {"Rohan": 40}}})
    ok("fixed rent saved", call("/api/fixed", {"payee": "Jyotsna Mohan Verma", "category": "Rent", "day": 1})[0] == 200)
    ok("missing rent is asked for", [x["payee"] for x in call("/api/tag")[1]["missing"]] == ["Jyotsna Mohan Verma"])
    BOX.append(mail(160, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("30000", "jyothsna.m@okicici JYOTHSNA MOHAN VE", d, "700000000040")))
    call("/api/sync", {}); time.sleep(1.5)
    r = [x for x in call("/api/txns")[1] if x["amount"] == 3000000][0]
    ok("rent tagged and split by itself, spelling aside", r["status"] == "done" and r["category"] == "Rent" and r["splits"] == {"Rohan": 1200000}, r)
    if NOW.strftime("%Y-%m") == mm: ok("no longer missing", call("/api/tag")[1]["missing"] == [])
    call("/api/txn", {"kind": "expense", "merchant": "Jyotsna Mohan Verma", "amount": 3100000, "category": "Rent", "purpose": "House", "ts": D.isoformat()})
    BOX.append(mail(161, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("31000", "jyothsna.m@okicici JYOTHSNA MOHAN VE", d, "700000000041")))
    call("/api/sync", {}); time.sleep(1.5)
    ok("late mail does not double a hand-added rent", sorted(x["kind"] for x in call("/api/txns")[1] if x["amount"] == 3100000) == ["expense", "ignored"])
    call("/api/fixed", {"payee": "Devika Nair Menon", "category": "Rent", "day": 1, "amount": 3120000})
    BOX.append(mail(170, "HSBC <hsbc@mail.hsbc.co.in>", "Debit", "INR 31,200.00 has been debited from your account XXXXXX2044 on %s for UPI payment to 9000012345@ybl. UPI Ref 611100002222." % d))
    BOX.append(mail(171, "HSBC <hsbc@mail.hsbc.co.in>", "Debit", "INR 30,500.00 has been debited from your account XXXXXX2044 on %s for UPI payment to 9000012345@ybl. UPI Ref 611100002223." % d))
    call("/api/sync", {}); time.sleep(1.5)
    x = {y["amount"]: y for y in call("/api/txns")[1] if y["acct"] == "2044"}
    ok("rent known by exact amount when the name is missing", x[3120000]["category"] == "Rent" and x[3120000]["status"] == "done" and x[3120000]["splits"] and x[3050000]["status"] == "new", x)
    BOX.append(mail(162, "Some Bank <info@somebank.in>", "Paid", "Rs 1 debited"))
    h = call("/api/hunt", {"text": "Jyothsna"})[1]
    ok("finder explains each mail", any("does not read" in x["status"] for x in h["found"]) and any(x["status"].startswith("In your list") for x in h["found"]) and h["banks"], h)
    n = call("/api/skip_older", {})[1]["n"]
    ok("nothing from yesterday is skipped", n == 0, n)
    before = len(call("/api/txns")[1])
    ok("remove Gmail and its payments", call("/api/account/remove", {"email": "me@gmail.com", "payments": True})[0] == 200)
    left = call("/api/txns")[1]
    ok("only hand-made entries stay", left and all(x["source"] == "manual" for x in left) and before > len(left))


def two_gmails():
    """A new person with two Gmail accounts. A mail that reaches both is counted once."""
    h4 = tempfile.mkdtemp(); e4 = dict(env, KHARCHA_HOME=h4 + "/data")
    a = subprocess.Popen([sys.executable, APP, "background"], env=e4, stdout=subprocess.PIPE); a.stdout.readline()
    try:
        st = call("/api/state")[1]
        ok("new person starts empty", not (st["own"]["names"] or st["fixed"] or st["people"] or st["accounts"] or st["cards"]))
        call("/api/account", {"email": "one@gmail.com", "password": "abcdefghijklmnop"}); wait_sync()
        n = len(call("/api/txns")[1])
        BOX.append(mail(900, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("77.00", "swiggy@icici SWIGGY", d, "799999999999")))
        call("/api/account", {"email": "two@gmail.com", "password": "abcdefghijklmnop"}); time.sleep(2)
        ok("two Gmail accounts, nothing doubled", len(call("/api/state")[1]["accounts"]) == 2 and len(call("/api/txns")[1]) == n + 1)
        ok("wrong UPI digits refused", call("/api/fixed", {"payee": "Some Landlord", "category": "Rent", "ends": "12"})[0] == 400)
    finally:
        a.kill(); a.wait()


def family():
    """Family support marked as Me by version 2.1 is corrected when the new version starts."""
    import sqlite3
    h3 = tempfile.mkdtemp(); e3 = dict(env, KHARCHA_HOME=h3 + "/data")
    def start():
        a = subprocess.Popen([sys.executable, APP, "background"], env=e3, stdout=subprocess.PIPE); a.stdout.readline(); return a
    a = start()
    try:
        for m, c, p in (("Maa", "Family support", "Me"), ("Shop", "Gifts", "Me"), ("Cab", "Fuel", "Me"), ("Dad", "Family support", "Friends")):
            call("/api/txn", {"kind": "expense", "merchant": m, "amount": 10000, "category": c, "purpose": p})
    finally:
        a.kill(); a.wait()
    c = sqlite3.connect(h3 + "/data/kharcha.db"); c.execute("pragma user_version=2"); c.commit(); c.close()
    a = start()
    try:
        got = {x["merchant"]: x["purpose"] for x in call("/api/txns")[1]}
        ok("family and gifts corrected, other choices kept", got == {"Maa": "Family", "Shop": "Gift", "Cab": "Me", "Dad": "Friends"}, got)
        ok("copy kept first", Path(h3 + "/data/backups/before-version-2.2.db").exists())
    finally:
        a.kill(); a.wait()


def backup_and_reread():
    """Restore a backup on a fresh computer, and read skipped mails again."""
    h5 = tempfile.mkdtemp(); e5 = dict(env, KHARCHA_HOME=h5 + "/data"); f = h5 + "/copy.db"
    def start(e):
        a = subprocess.Popen([sys.executable, APP, "background"], env=e, stdout=subprocess.PIPE); a.stdout.readline(); return a
    BOX.append(mail(950, "Some Bank <alerts@tinybank.example>", "Spent", "INR 910.00 spent on your Tiny Bank Credit Card ending 1212 at BOOK CORNER on %s." % d))
    BOX.append(mail(951, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("61.00", "swiggy@icici SWIGGY", d, "788888888888")))
    BOX.append(mail(952, "HDFC Bank <alerts@hdfcbank.net>", "UPI again", UPI % ("61.00", "swiggy@icici SWIGGY", d, "788888888888")))
    a = start(e5)
    try:
        call("/api/account", {"email": "me@gmail.com", "password": "abcdefghijklmnop"}); wait_sync()
        ok("unknown bank not read", not any(x["amount"] == 91000 for x in call("/api/txns")[1]))
        call("/api/txn/delete", {"id": [x for x in call("/api/txns")[1] if x["amount"] == 6100][0]["id"]})
        call("/api/domain", {"domain": "tinybank.example"})
        ok("read again starts", call("/api/reread", {})[0] == 200); time.sleep(2)
        got = [x["amount"] for x in call("/api/txns")[1]]
        ok("new bank picked up from old mail", got.count(91000) == 1)
        ok("deleted payment stays deleted, even its second mail", 6100 not in got)
        n = len(got)
        Path(f).write_bytes(call("/api/backup.db")[1])
    finally:
        a.kill(); a.wait()
    e6 = dict(env, KHARCHA_HOME=h5 + "/new")
    run = lambda x: subprocess.run([sys.executable, APP, "restore", x], env=e6, capture_output=True, text=True)
    ok("restore refuses other files", run(APP).returncode != 0 and run(h5 + "/nothing.db").returncode != 0)
    ok("restore works", run(f).returncode == 0)
    a = start(e6)
    try:
        ok("everything is back", len(call("/api/txns")[1]) == n)
        ok("restore refuses while running", run(f).returncode != 0)
    finally:
        a.kill(); a.wait()


try:
    s, j, _ = call("/api/account", {"email": "me@gmail.com", "password": "zzzz zzzz zzzz zzzz"})
    ok("wrong app password refused", s == 400 and "did not accept" in j["error"], j)
    ok("not saved after refusal", not call("/api/state")[1]["accounts"])
    call("/api/person", {"name": "Rohan", "flatmate": True})
    call("/api/house_shares", {"shares": {"*": {"Rohan": 50}, "Rent": {"Rohan": 40}}})
    s, j, _ = call("/api/account", {"email": "me@gmail.com", "password": "abcd efgh ijkl mnop"})
    ok("account added", s == 200, j)
    st = wait_sync()
    ok("mailbox opened read-only", any(x.upper().startswith("EXAMINE") for x in LOG) and not any(x.upper().startswith(("SELECT", "STORE", "UID STORE")) for x in LOG))
    ok("search limited to bank senders", any("from:hdfcbank.net" in x for x in LOG))
    tx = {x["merchant"]: x for x in call("/api/txns")[1]}
    ok("payments found", len(tx) == 4, list(tx))
    ok("same UPI reference counted once", len([1 for x in call("/api/txns")[1] if x["merchant"] == "Suresh Reddy"]) == 1)
    ok("fakes ignored", not any(x["amount"] in (9999900, 8888800) for x in tx.values()))
    ok("one unreadable mail kept, numbers hidden", st["to_look"] == 1 and "123456789012" not in json.dumps(call("/api/look")[1]))
    ok("bill is not spending", tx["Axis card bill"]["kind"] == "bill" and tx["Axis card bill"]["status"] == "done")
    ok("groceries suggested with half split", tx["Blinkit"]["category"] == "Groceries" and tx["Blinkit"]["splits"] == {"Rohan": 30000} and tx["Blinkit"]["status"] == "new")
    rent = tx["Suresh Reddy"]
    s, j, _ = call("/api/txn", {"id": rent["id"], "category": "Rent", "purpose": "House", "splits": {"Rohan": 160000}, "always": True})
    ok("rent saved 60/40", s == 200, j)
    ok("untagged splits are not owed yet", call("/api/people")[1]["Rohan"] == 160000)
    ok("one tap house", call("/api/quick", {"id": tx["Blinkit"]["id"], "purpose": "House"})[0] == 200)
    ok("Rohan owes 1600 + 300", call("/api/people")[1]["Rohan"] == 190000)
    call("/api/txn", {"kind": "expense", "merchant": "Gas", "amount": 100000, "category": "Gas and water", "purpose": "House", "person": "Rohan", "splits": {"Rohan": 50000}})
    ok("Rohan paid 1000 for both, so minus 500", call("/api/people")[1]["Rohan"] == 140000)
    call("/api/txn", {"kind": "settlement", "direction": "credit", "person": "Rohan", "amount": 140000, "merchant": "Rohan"})
    ok("settled", call("/api/people")[1]["Rohan"] == 0)
    m = rent["ts"][:7]
    sm = call("/api/summary?month=" + m)[1]
    this = NOW.strftime("%Y-%m") == m
    ok("untagged spending counts: 2400 + 300 + 250 (+500)", sm["mine"] == 240000 + 30000 + 25000 + (50000 if this else 0), sm["mine"])
    ok("left my accounts = 4850", sm["paid"] == 485000, sm["paid"])
    ok("splitting more than the total refused", call("/api/txn", {"id": rent["id"], "splits": {"Rohan": 500000}})[0] == 400)
    BOX.append(mail(20, "HDFC Bank <alerts@hdfcbank.net>", "UPI", UPI % ("5000.00", "landlord@okaxis SURESH REDDY", d, "632415987777")))
    call("/api/sync", {}); time.sleep(1.5)
    r2 = [x for x in call("/api/txns")[1] if x["amount"] == 500000 and x["merchant"] == "Suresh Reddy"]
    ok("next rent tagged by itself at 40%", len(r2) == 1 and r2[0]["status"] == "done" and r2[0]["splits"] == {"Rohan": 200000}, r2)
    call("/api/txn/delete", {"id": r2[0]["id"]}); call("/api/sync", {}); time.sleep(1.5)
    ok("a deleted payment does not come back", not [x for x in call("/api/txns")[1] if x["amount"] == 500000])
    j = call("/api/paste", {"text": "Sent Rs.250.00\nFrom HDFC Bank A/C *1234\nTo SWIGGY\nOn %s\nRef 426712345678" % D.strftime("%d/%m/%y")})[1]
    ok("pasted SMS understood", j.get("merchant") == "Swiggy" and j["amount"] == 25000, j)
    ok("CSV", b"Suresh Reddy" in call("/api/export.csv")[1])
    tsv = call("/api/moneymanager.tsv")[1].decode().splitlines()
    ok("Money Manager file, my share", any("\tRent\t" in x and "\t2400.00\tExpenses\t" in x for x in tsv), tsv)
    ok("backup opens", call("/api/backup.db")[1][:15] == b"SQLite format 3")
    # ---- safety
    ok("trick domain blocked", call("/api/state", host="evil.example")[0] == 401)
    ok("other websites cannot post", call("/api/txn/delete", {"id": 1}, mark=False)[0] == 403)
    ok("phone needs PIN set", call("/api/phone", {"on": True})[0] == 400)
    ok("phone on", call("/api/phone", {"on": True, "pin": "246810"})[0] == 200)
    ok("phone blocked without PIN", call("/api/state", port=8766)[0] == 401)
    ok("phone claiming to be localhost still blocked", call("/api/txns", port=8766, host="localhost")[0] == 401)
    ok("wrong PIN", call("/api/login", {"pin": "111111"}, port=8766)[0] == 400)
    ck = call("/api/login", {"pin": "246810"}, port=8766)[2].split(";")[0]
    ok("right PIN works", call("/api/state", port=8766, cookie=ck)[0] == 200)
    ok("phone cannot add Gmail", call("/api/account", {"email": "a@gmail.com", "password": "abcdefghijklmnop"}, port=8766, cookie=ck)[0] == 400)
    for _ in range(5): call("/api/login", {"pin": "000000"}, port=8766)
    ok("locked after 5 wrong PINs", "Too many" in call("/api/login", {"pin": "246810"}, port=8766)[1]["error"])
    call("/api/phone", {"on": False}); time.sleep(.7)
    try: call("/api/state", port=8766); shut = False
    except OSError: shut = True
    ok("phone off closes the door", shut)
    ok("data folder private", oct(os.stat(home + "/data").st_mode)[-3:] == "700" and oct(os.stat(home + "/data/kharcha.db").st_mode)[-3:] == "600")
    dbtext = Path(home + "/data/kharcha.db").read_bytes()
    ok("app password not in the database", b"abcdefghijklmnop" not in dbtext)
    # ---- Claude connection
    Path(home + "/data/kharcha.py").write_text(Path(APP).read_text())
    subprocess.run([sys.executable, APP, "connect-claude"], env=env, check=True, stdout=subprocess.DEVNULL)
    cj = json.loads(Path(conf).read_text())
    ok("Claude settings kept", cj["keep"] == 1 and "other" in cj["mcpServers"] and "kharcha" in cj["mcpServers"])
    bid = [x for x in call("/api/txns?status=new")[1]][0]["id"]
    q = [("initialize", {"protocolVersion": "2025-06-18"}), ("tools/list", {}), ("tools/call", {"name": "month_summary", "arguments": {"month": m}}),
         ("tools/call", {"name": "tag_payment", "arguments": {"id": bid, "category": "Shopping", "purpose": "Me"}}), ("tools/call", {"name": "tag_payment", "arguments": {"id": bid, "category": "Nope", "purpose": "Me"}})]
    out = subprocess.run([sys.executable, APP, "mcp"], env=env, text=True, capture_output=True,
                         input="\n".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": a, "params": b}) for i, (a, b) in enumerate(q)) + "\n").stdout.splitlines()
    r = [json.loads(x) for x in out]
    ok("Claude tools answer", len(r) == 5 and len(r[1]["result"]["tools"]) == 5 and not r[2]["result"]["isError"] and not r[3]["result"]["isError"] and r[4]["result"]["isError"], out)
    ok("Claude sees rupees", json.loads(r[2]["result"]["content"][0]["text"])["paid"] == 4850.0)
    v2()
    app.kill(); app.wait(); BOX[:] = BOX[:9]; backup_and_reread(); family(); two_gmails()
    print(n_ok, "checks passed")
finally:
    app.kill()
