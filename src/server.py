# ---------------------------------------------------------------- app
import csv, email, email.header, email.policy, email.utils, hashlib, hmac, imaplib, io, json, os, plistlib, secrets
import shutil, socket, sqlite3, ssl, subprocess, sys, tempfile, threading, time, webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "3.0"
PORT, PHONE_PORT = 8765, 8766       # change these if another program uses them
MAC = sys.platform == "darwin"
TESTING = bool(os.environ.get("KHARCHA_TEST_IMAP"))
KEYCHAIN = MAC and not TESTING      # tests must not touch the real Keychain
HOME = Path(os.environ.get("KHARCHA_HOME") or
            (Path.home() / "Library/Application Support/Kharcha" if MAC else Path.home() / ".kharcha"))
DEMO = False
SERVICE = "Kharcha Gmail"
LABEL = "com.kharcha.local"
SYNC_EVERY = 15 * 60

CATEGORIES = ["Rent", "Electricity", "Maintenance", "Phone and internet", "Gas and water", "House help", "Groceries",
              "Home things", "Food delivery", "Eating out", "Cabs and local travel", "Fuel", "Shopping", "Health", "Fitness",
              "Subscriptions", "Fun", "Trips", "Gifts", "Family support", "Fees and charges", "Cash", "Other"]
HOUSE = ["Rent", "Electricity", "Maintenance", "Phone and internet", "Gas and water", "House help", "Groceries", "Home things"]
PURPOSES = ["Me", "House", "Family", "Friends", "Gift"]
KINDS = ["expense", "income", "refund", "bill", "investment", "settlement", "ignored"]

SCHEMA = """
create table if not exists accounts(email text primary key, added text, backfill int, last_sync text, last_error text, read int default 0);
create table if not exists txns(id integer primary key, source text, msg text unique, ts text not null, amount int not null,
  direction text not null, kind text not null, merchant text not null, raw text, mkey text, bank text, acct text, method text,
  ref text, exact int default 0, category text, purpose text, note text default '', person text, status text not null default 'new',
  known int default 0, created text);
create index if not exists txns_ts on txns(ts);
create index if not exists txns_ref on txns(ref);
create table if not exists splits(txn int not null references txns(id) on delete cascade, person text not null, amount int not null, primary key(txn, person));
create table if not exists people(name text primary key, flatmate int default 0);
create table if not exists rules(mkey text primary key, category text, purpose text, shares text, kind text);
create table if not exists cards(key text primary key, name text);
create table if not exists look(id integer primary key, msg text unique, ts text, bank text, subject text, text text, guess text, status text default 'open');
create table if not exists gone(msg text primary key, ref text, amount int);
create table if not exists seen(msg text primary key);
create table if not exists skipped(bank text, reason text, n int, primary key(bank, reason));
create table if not exists settings(k text primary key, v text);
create table if not exists sessions(h text primary key, made int);
"""


class Oops(Exception):
    """A problem the person can fix. The message is shown as it is."""


def db():
    HOME.mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)
    path = HOME / "kharcha.db"
    con = sqlite3.connect(str(path), timeout=20)
    os.chmod(path, 0o600)
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys=on")
    return con


def init():
    con = db()
    con.execute("pragma journal_mode=wal")
    con.executescript(SCHEMA)
    migrate(con)
    family_fix(con)
    if con.execute("pragma user_version").fetchone()[0] < 4:
        reclassify(con)
        con.execute("pragma user_version=4")
    con.commit()
    con.close()


def family_fix(con):
    """Payments tagged Family support or Gifts but marked as for Me now count under Family or Gift too."""
    if con.execute("pragma user_version").fetchone()[0] >= 3:
        return
    wrong = "coalesce(purpose,'Me')='Me' and category=?"
    pairs = (("Family", "Family support"), ("Gift", "Gifts"))
    if any(con.execute("select 1 from txns where status='done' and " + wrong, (c,)).fetchone() for _, c in pairs):
        con.commit()
        (HOME / "backups").mkdir(exist_ok=True)
        write_backup(HOME / "backups/before-version-2.2.db")
    for p, c in pairs:
        con.execute("update txns set purpose=? where status='done' and kind in ('expense','refund') and " + wrong, (p, c))
        con.execute("update rules set purpose=? where coalesce(kind,'')<>'ignored' and " + wrong, (p, c))
    con.execute("pragma user_version=3")


def migrate(con):
    """Version 1 data moves over in place. A copy is kept first."""
    if con.execute("pragma user_version").fetchone()[0] >= 2:
        return
    old = con.execute("select count(*) from txns").fetchone()[0] or con.execute("select count(*) from accounts").fetchone()[0]
    if old:
        (HOME / "backups").mkdir(exist_ok=True)
        write_backup(HOME / "backups/before-version-2.db")
    for table, col in (("txns", "account text"), ("txns", "grp text default 'shop'"), ("txns", "why text"), ("seen", "account text"), ("accounts", "reread int default 0")):
        if col.split()[0] not in [r["name"] for r in con.execute("pragma table_info(%s)" % table)]:
            con.execute("alter table %s add column %s" % (table, col))
    if old:
        # Read the bank mails once more, only to note which Gmail each payment came from.
        con.execute("update accounts set reread=1")
        con.execute("update txns set why='Card bill' where kind='bill'")
        con.execute("update txns set why='Investment' where kind='investment'")
        reclassify(con)
    con.execute("pragma user_version=2")


def getset(con, k, default=None):
    r = con.execute("select v from settings where k=?", (k,)).fetchone()
    return json.loads(r["v"]) if r else default


def putset(con, k, v):
    con.execute("insert or replace into settings values(?,?)", (k, json.dumps(v)))


def now():
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- passwords (macOS Keychain)
def pw_set(addr, pw):
    if KEYCHAIN:
        # Sent on stdin so it never shows in the process list.
        cmd = 'add-generic-password -U -s "%s" -a "%s" -w "%s"\n' % (SERVICE, addr, pw)
        r = subprocess.run(["/usr/bin/security", "-i"], input=cmd, text=True, capture_output=True)
        if r.returncode or pw_get(addr) != pw:
            raise Oops("Your Mac's Keychain refused to save the password. Unlock the Mac and try again.")
        return
    f = HOME / "secrets.json"
    d = json.loads(f.read_text()) if f.exists() else {}
    d[addr] = pw
    f.touch(mode=0o600)
    os.chmod(f, 0o600)
    f.write_text(json.dumps(d))


def pw_get(addr):
    if KEYCHAIN:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", addr, "-w"],
                           text=True, capture_output=True)
        return r.stdout.strip() if r.returncode == 0 else None
    f = HOME / "secrets.json"
    return json.loads(f.read_text()).get(addr) if f.exists() else None


def pw_del(addr):
    if KEYCHAIN:
        subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", SERVICE, "-a", addr], capture_output=True)
        return
    f = HOME / "secrets.json"
    if f.exists():
        d = json.loads(f.read_text())
        d.pop(addr, None)
        f.write_text(json.dumps(d))


# ---------------------------------------------------------------- Gmail
def imap_open(addr, pw):
    test = os.environ.get("KHARCHA_TEST_IMAP")       # "host:port", used only by the test suite
    try:
        if test:
            h, p = test.split(":")
            c = imaplib.IMAP4(h, int(p), timeout=20)
        else:
            ctx = ssl.create_default_context()
            if not ctx.get_ca_certs() and os.path.exists("/etc/ssl/cert.pem"):
                ctx.load_verify_locations("/etc/ssl/cert.pem")
            c = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ctx, timeout=60)
    except (OSError, ssl.SSLError) as e:
        raise Oops("Could not reach Gmail. Check the internet connection. (%s)" % e)
    try:
        c.login(addr, pw)
    except imaplib.IMAP4.error:
        raise Oops("Gmail did not accept this app password. Create a new one at myaccount.google.com/apppasswords and paste all 16 letters. "
                   "Your normal Gmail password will not work here.")
    return c


def all_mail(c):
    ok, rows = c.list()
    for r in rows or []:
        s = r.decode("utf-8", "replace") if isinstance(r, bytes) else ""
        if "\\All" in s:
            m = re.search(r'"([^"]+)"\s*$', s)
            if m:
                return m.group(1)
    return "INBOX"


def header(v):
    try:
        return str(email.header.make_header(email.header.decode_header(v or "")))
    except Exception:
        return v or ""


def body_of(msg):
    plain, rich = [], []
    for part in msg.walk():
        if part.get_content_maintype() != "text" or part.get_filename():
            continue
        try:
            raw = part.get_payload(decode=True) or b""
            t = raw.decode(part.get_content_charset() or "utf-8", "replace")
        except (LookupError, ValueError):
            t = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        (rich if part.get_content_subtype() == "html" else plain).append(t)
    return "\n".join(plain), "\n".join(rich)


def hunt(con, text):
    """Look through every connected Gmail for one payment, whoever sent the mail, and say what became of it."""
    out = []
    accs = [r["email"] for r in con.execute("select email from accounts")]
    if not accs:
        raise Oops("Add a Gmail account first.")
    forms = [text]
    if re.fullmatch(r"[\d,]+(?:\.\d+)?", text):          # banks write 25000, 25,000 and 25000.00
        n = int(float(text.replace(",", "")))
        s = str(n)
        head, tail = s[:-3], s[-3:]
        ind = (re.sub(r"(?<=\d)(?=(?:\d\d)+$)", ",", head) + "," + tail) if head else tail
        forms = sorted({s, ind, s + ".00", ind + ".00"})
    q = "{%s} newer_than:120d" % " ".join(forms) if len(forms) > 1 else "%s newer_than:120d" % text
    for a in accs:
        c = imap_open(a, pw_get(a) or "")
        try:
            c.select('"%s"' % all_mail(c), readonly=True)
            ok, data = c.uid("SEARCH", None, "X-GM-RAW", '"%s"' % q)
            uids = (data[0].split() if ok == "OK" and data and data[0] else [])[-15:]
            if not uids:
                continue
            ok, rows = c.uid("FETCH", b",".join(uids).decode(), "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM DATE SUBJECT)])")
            for r in rows or []:
                if not isinstance(r, tuple):
                    continue
                m = email.message_from_bytes(r[1])
                frm = email.utils.parseaddr(header(m.get("From")))[1]
                key = hashlib.sha256((m.get("Message-ID") or "").strip().encode("utf-8", "replace")).hexdigest()[:32]
                t = con.execute("select * from txns where msg=?", (key,)).fetchone()
                if t:
                    st = "In your list: %s, ₹%s, %s" % (t["merchant"], format(t["amount"] / 100.0, ",.0f"), t["why"] or ("tagged" if t["status"] == "done" else "waiting to be tagged"))
                elif con.execute("select 1 from look where msg=? and status='open'", (key,)).fetchone():
                    st = "Could not be read fully. It is waiting under To tag."
                elif not bank_for(frm, extra_domains(con)):
                    st = "Kharcha does not read mail from this sender"
                elif con.execute("select 1 from seen where msg=?", (key,)).fetchone():
                    st = "Read, but it did not look like a new payment"
                else:
                    st = "Not read yet. Press Sync."
                out.append(dict(account=a, sender=frm, subject=mask(header(m.get("Subject")))[:140], date=(m.get("Date") or "")[:16], status=st,
                                domain=frm.split("@")[-1].lower() if st.startswith("Kharcha does") else None))
        finally:
            try:
                c.logout()
            except Exception:
                pass
    banks = [dict(bank=r["bank"], last=r["l"][:10]) for r in con.execute(
        "select bank, max(ts) l from txns where source='gmail' and direction='debit' and kind<>'bill' and bank is not null group by bank order by l desc")]
    return dict(found=out[::-1], banks=banks)


sync_lock = threading.Lock()
sync_state = {"running": False, "text": ""}


def extra_domains(con):
    return {d: d.split(".")[0].title() for d in getset(con, "extra_domains", [])}


def sync_account(addr):
    con = db()
    try:
        acc = con.execute("select * from accounts where email=?", (addr,)).fetchone()
        if not acc:
            return 0
        pw = pw_get(addr)
        if not pw:
            raise Oops("The app password for this Gmail is missing. Remove the account and add it again.")
        extra = extra_domains(con)
        if acc["reread"]:
            since = datetime.fromisoformat(acc["added"]) - timedelta(days=(acc["backfill"] or 90) + 4)
        elif acc["last_sync"]:
            since = datetime.fromisoformat(acc["last_sync"]) - timedelta(days=3)
        else:
            since = datetime.now() - timedelta(days=acc["backfill"] or 90)
        c = imap_open(addr, pw)
        added = 0
        try:
            box = all_mail(c)
            ok, _ = c.select('"%s"' % box, readonly=True)       # read-only: nothing is marked read or changed
            if ok != "OK":
                raise Oops("Gmail would not open the mailbox. In Gmail settings, under Labels, allow 'All Mail' to show in IMAP.")
            q = "{%s} after:%s" % (" ".join("from:" + d for d in list(BANK_DOMAINS) + list(extra)), since.strftime("%Y/%m/%d"))
            ok, data = c.uid("SEARCH", None, "X-GM-RAW", '"%s"' % q)
            if ok != "OK":
                raise Oops("Gmail did not run the search. Try Sync again in a minute.")
            uids = data[0].split() if data and data[0] else []
            for i in range(0, len(uids), 40):
                sync_state["text"] = "%s: read %d of %d bank mails" % (addr, i, len(uids))
                ok, rows = c.uid("FETCH", b",".join(uids[i:i + 40]).decode(), "(BODY.PEEK[]<0.400000>)")
                if ok != "OK":
                    raise Oops("Gmail stopped sending mail part-way. Press Sync to continue.")
                for r in rows or []:
                    if isinstance(r, tuple):
                        con.execute("savepoint one")
                        try:
                            added += take_mail(con, r[1], extra, addr)
                        except Exception as e:      # one odd mail must not hold up the rest
                            con.execute("rollback to one")
                            print("mail skipped:", type(e).__name__, file=sys.stderr, flush=True)
                            con.execute("insert into skipped values('Unknown','could not be opened',1) on conflict(bank,reason) do update set n=n+1")
                        con.execute("release one")
                con.commit()
        finally:
            try:
                c.logout()
            except Exception:
                pass
        con.execute("update accounts set last_sync=?, last_error=null, reread=0, read=read+? where email=?", (now(), len(uids), addr))
        con.commit()
        return added
    except (imaplib.IMAP4.error, OSError, Oops) as e:
        con.rollback()
        con.execute("update accounts set last_error=? where email=?", (str(e)[:300], addr))
        con.commit()
        raise Oops(str(e))
    finally:
        con.close()


def sync_all():
    if DEMO:
        return {"added": 0, "errors": []}
    if not sync_lock.acquire(blocking=False):
        return {"busy": True}
    sync_state.update(running=True, text="Connecting to Gmail")
    added, errors = 0, []
    try:
        con = db()
        accs = [r["email"] for r in con.execute("select email from accounts")]
        con.close()
        for a in accs:
            try:
                added += sync_account(a)
            except Oops as e:
                errors.append("%s: %s" % (a, e))
            except Exception as e:
                errors.append("%s: unexpected problem (%s)" % (a, type(e).__name__))
                print("sync:", repr(e), file=sys.stderr, flush=True)
        con = db()
        hide_orphans(con)
        reclassify(con)
        con.commit()
        con.close()
        return {"added": added, "errors": errors}
    finally:
        sync_state.update(running=False, text="")
        sync_lock.release()


def take_mail(con, raw, extra=None, account=None):
    msg = email.message_from_bytes(raw)
    mid = (msg.get("Message-ID") or "").strip() or hashlib.sha256(raw).hexdigest()
    key = hashlib.sha256(mid.encode("utf-8", "replace")).hexdigest()[:32]
    if con.execute("select 1 from seen where msg=?", (key,)).fetchone():
        con.execute("update txns set account=? where msg=? and account is null", (account, key))
        con.execute("update seen set account=? where msg=? and account is null", (account, key))
        return 0
    con.execute("insert into seen(msg, account) values(?,?)", (key, account))
    sender = email.utils.parseaddr(header(msg.get("From")))[1]
    bank = bank_for(sender, extra)
    # Gmail writes this header itself. A mail that fails the check is a fake.
    auth = msg.get("Authentication-Results") or ""
    if not bank or re.search(r"dmarc=fail", auth, re.I):
        return 0
    try:
        d = email.utils.parsedate_to_datetime(msg.get("Date"))
        got = d.astimezone().replace(tzinfo=None) if d.tzinfo else d
    except (TypeError, ValueError, OverflowError):
        got = datetime.now()
    subject = header(msg.get("Subject"))
    plain, rich = body_of(msg)
    kind, out = "skip", "no payment in it"
    rank = {"skip": 0, "look": 1, "txn": 2}
    for t in (rich, plain):                 # banks often leave the plain copy empty or cut short
        if t.strip():
            k2, o2 = read_alert(bank, subject, t, got)
            if rank[k2] >= rank[kind] or (k2 == "skip" and o2 in ("otp", "failed", "future")):
                kind, out = k2, o2
            if kind == "txn" or (kind == "skip" and out in ("otp", "failed", "future")):
                break
    return file_result(con, kind, out, key, bank, subject, rich or plain, got, account)


def file_result(con, kind, out, key, bank, subject, body, got, account=None):
    if kind == "skip":
        con.execute("insert into skipped values(?,?,1) on conflict(bank,reason) do update set n=n+1", (bank, out))
        return 0
    if kind == "look":
        con.execute("insert or ignore into look(msg,ts,bank,subject,text,guess) values(?,?,?,?,?,?)",
                    (key, got.isoformat(timespec="seconds"), bank, mask(to_text(subject))[:200], mask(to_text(body))[:700], json.dumps(out)))
        return 0
    return 1 if add_txn(con, out, key, "gmail", account) else 0


def is_copy(con, o):
    """Banks often send two mails for one payment."""
    if o.get("ref"):
        if con.execute("select 1 from gone where ref=? and amount=?", (o["ref"], o["amount"])).fetchone():
            return -1       # the person deleted this payment, so its second mail must not bring it back
        r = con.execute("select id from txns where ref=? and amount=? and direction=?", (o["ref"], o["amount"], o["direction"])).fetchone()
        if r:
            return r["id"]
    if o.get("exact"):
        r = con.execute("select id from txns where exact=1 and ts=? and amount=? and acct=? and direction=?",
                        (o["ts"], o["amount"], o["acct"], o["direction"])).fetchone()
        if r:
            return r["id"]
    return None


def words(s):
    return set(merchant_key(s).split())


def is_own(con, o):
    """Money moving between the person's own accounts."""
    own = getset(con, "own", {})
    raw = (o.get("raw") or "").lower()
    if any(u in raw.split() for u in own.get("upis", [])):
        return True
    for n in own.get("names", []):
        w = words(n)
        if w and (merchant_key(n) == merchant_key(o["merchant"]) or (len(w) > 1 and w <= words(o["merchant"] + " " + raw.split("@")[0]))):
            return True
    m = re.fullmatch(r"Account ending (\d{4})", o["merchant"])
    return bool(m and "@" not in raw and (m[1] in own.get("last4", []) or con.execute("select 1 from txns where acct=?", (m[1],)).fetchone()))


def classify(con, o):
    """-> (kind, status, group, why). Only shop payments go on the daily list."""
    k = o["kind"]
    if k == "bill":
        return k, "done", "shop", "Card bill"
    if k == "investment":
        return k, "done", "shop", "Investment"
    if k in ("expense", "income") and is_own(con, o):
        return "ignored", "done", "shop", "Own transfer"
    if k == "ignored":
        return k, "done", "shop", "Loan or EMI"
    if k == "expense" and fixed_for(con, o):
        return k, "new", "shop", None
    # Nothing that comes in changes spending. Shop refunds need no action either.
    if k == "refund" or (k == "income" and o.get("category") and is_shop(o)):
        return "refund", "done", "in", "Refund"
    if k == "income":
        return k, "new", "in", None
    if k == "expense" and not is_shop(o):
        return k, "new", "other", None
    return k, "new", "shop", None


def fixed_for(con, o):
    seen = "%s %s" % (o.get("merchant") or "", re.sub(r"\S+@\S+", " ", o.get("raw") or ""))
    fx = getset(con, "fixed", [])
    near = lambda f: not f.get("amount") or abs(o["amount"] - f["amount"]) <= f["amount"] * 0.25
    hit = next((f for f in fx if same_payee(f["payee"], seen) and near(f)), None)
    if not hit and re.fullmatch(r"(?:Account ending )?[\d\s]+", (o.get("merchant") or "").strip()):
        # The bank gave only a number or a phone-style UPI ID. The exact monthly amount settles it.
        # Or the ID ends the way we expect and the amount is close, as when something was adjusted that month.
        num = re.sub(r"\D", "", (o.get("raw") or "").split("@")[0]) or re.sub(r"\D", "", o["merchant"])
        hit = next((f for f in fx if f.get("amount") and (f["amount"] == o["amount"] or (
            f.get("ends") and num.endswith(f["ends"]) and near(f)))), None)
    return hit


def fixed_missing(con):
    """Monthly payments that are due by now but have not shown up."""
    out, month, day = [], datetime.now().strftime("%Y-%m"), datetime.now().day
    for f in getset(con, "fixed", []):
        if day < f["day"] or month in f.get("skip", []):
            continue
        rows = con.execute("select * from txns where kind='expense' and status='done' order by ts desc").fetchall()
        mine = [r for r in rows if (fixed_for(con, dict(r)) or {}).get("payee") == f["payee"] or
                (r["source"] == "manual" and r["category"] == f["category"] and same_payee(f["payee"], r["merchant"]))]
        if any(r["ts"][:7] == month for r in mine):
            continue
        amount = f.get("amount") or (mine[0]["amount"] if mine else 0)
        out.append(dict(f, amount=amount, ts="%s-%02dT12:00:00" % (month, f["day"])))
    return out


def rule_key(mk, kind):
    return "in:" + mk if kind == "income" else mk


def purpose_for(kind, category):
    if kind not in ("expense", "refund") or not category:
        return None
    return "House" if category in HOUSE else "Gift" if category == "Gifts" else "Family" if category == "Family support" else "Me"


def settle_new(con, tid, o, kind, mk):
    """Apply a remembered choice, or suggest the usual house split."""
    if kind not in ("expense", "income"):
        set_splits(con, tid, o["amount"])
        return
    rule = con.execute("select * from rules where mkey=?", (rule_key(mk, kind),)).fetchone()
    fixed = fixed_for(con, o) if kind == "expense" else None
    if fixed:
        byhand = con.execute("select merchant, ts from txns where source='manual' and kind='expense' and amount=? and substr(ts,1,7)=?", (o["amount"], o["ts"][:7])).fetchall()
        if any(same_payee(fixed["payee"], x["merchant"]) for x in byhand):
            con.execute("update txns set kind='ignored', status='done', why='Already added by hand' where id=?", (tid,))
            return
        purpose = "House" if fixed["category"] in HOUSE else "Me"
        con.execute("update txns set category=?, purpose=?, status='done', known=2 where id=?", (fixed["category"], purpose, tid))
        set_splits(con, tid, o["amount"], shares=house_shares(con, fixed["category"]) if purpose == "House" else {})
        return
    if rule:
        apply_rule(con, tid, o["amount"], kind, rule)
    elif purpose_for(kind, o.get("category")) == "House":
        set_splits(con, tid, o["amount"], shares=house_shares(con, o.get("category")))
    else:
        set_splits(con, tid, o["amount"])


def reclassify(con):
    """Run the current rules over everything not tagged yet. Tagged payments are never touched."""
    for r in con.execute("select * from txns where status='new' and source='gmail'").fetchall():
        merchant, cat, k2 = r["merchant"], r["category"], None
        if r["raw"]:
            merchant, cat, k2, _ = tidy_merchant(r["raw"])
        kind = "refund" if r["kind"] == "refund" else k2 or ("expense" if r["direction"] == "debit" else "income")
        if merchant == "ATM cash" or r["method"] == "ATM":
            merchant, cat, kind = "ATM cash", "Cash", "expense"
        o = dict(r, merchant=merchant, category=cat, kind=kind, shop=r["grp"] == "shop" and r["account"] is not None)
        kind, status, grp, why = classify(con, o)
        mk = merchant_key(merchant)
        con.execute("update txns set merchant=?, mkey=?, category=?, purpose=?, kind=?, status=?, grp=?, why=? where id=?",
                    (merchant, mk, cat, purpose_for(kind, cat), kind, status, grp, why, r["id"]))
        settle_new(con, r["id"], o, kind, mk)


def hide_orphans(con):
    """Untagged payments whose Gmail was removed in version 1."""
    if con.execute("select 1 from accounts").fetchone() and not con.execute("select 1 from accounts where reread=1").fetchone():
        con.execute("update txns set kind='ignored', status='done', why='From a removed Gmail' where source='gmail' and account is null and status='new'")


def add_txn(con, o, key, source, account=None):
    if is_copy(con, o):
        return None
    mk = merchant_key(o["merchant"])
    kind, status, grp, why = classify(con, o)
    cur = con.execute(
        "insert or ignore into txns(source,msg,ts,amount,direction,kind,merchant,raw,mkey,bank,acct,method,ref,exact,category,purpose,status,known,created,account,grp,why)"
        " values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (source, key, o["ts"], o["amount"], o["direction"], kind, o["merchant"][:80], o.get("raw"), mk, o.get("bank"), o.get("acct"),
         o.get("method"), o.get("ref"), int(bool(o.get("exact"))), o.get("category"), purpose_for(kind, o.get("category")), status,
         int(bool(o.get("known"))), now(), account, grp, why))
    if not cur.rowcount:
        return None
    tid = cur.lastrowid
    settle_new(con, tid, o, kind, mk)
    return tid


def apply_rule(con, tid, amount, kind, rule):
    if rule["kind"] == "ignored":
        con.execute("update txns set kind='ignored', status='done', why='You always ignore this' where id=?", (tid,))
        set_splits(con, tid, amount)
        return
    k = kind if kind == "refund" else (rule["kind"] or "expense")
    con.execute("update txns set category=?, purpose=?, kind=?, status='done' where id=?", (rule["category"], rule["purpose"], k, tid))
    set_splits(con, tid, amount, shares=json.loads(rule["shares"] or "{}"))


def house_shares(con, category):
    h = getset(con, "house_shares", {})
    s = h.get(category) or h.get("*") or {}
    names = {r["name"] for r in con.execute("select name from people")}
    return {p: v for p, v in s.items() if p in names}


def set_splits(con, tid, amount, shares=None, amounts=None):
    """shares are percentages, amounts are paise."""
    con.execute("delete from splits where txn=?", (tid,))
    if shares:
        amounts = {p: int(round(amount * float(v) / 100.0)) for p, v in shares.items()}
    amounts = {p: int(a) for p, a in (amounts or {}).items() if int(a) > 0}
    if sum(amounts.values()) > amount + len(amounts):
        raise Oops("The shares add up to more than the payment.")
    left = amount
    for p, a in amounts.items():
        a = min(a, left)
        left -= a
        if a > 0:
            con.execute("insert into splits values(?,?,?)", (tid, p, a))


# ---------------------------------------------------------------- reading it back
def rows_to_txns(con, rows):
    rows = list(rows)
    sp = {}
    ids = [r["id"] for r in rows]
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for s in con.execute("select * from splits where txn in (%s)" % ",".join("?" * len(part)), part):
            sp.setdefault(s["txn"], {})[s["person"]] = s["amount"]
    out = []
    for r in rows:
        d = {k: r[k] for k in ("id", "source", "ts", "amount", "direction", "kind", "merchant", "raw", "bank", "acct", "method",
                               "category", "purpose", "note", "person", "status", "grp", "why")}
        d["splits"] = sp.get(r["id"], {})
        d["mine"] = r["amount"] - sum(d["splits"].values())
        out.append(d)
    return out


# One rule decides what is counted: the type is Spending. Tagged or not makes no difference.
COUNTED = "(kind='expense')"


def find(con, month=None, status=None, q=None, category=None, purpose=None, card=None, kind=None, person=None, view=None, limit=2000):
    w, a = ["1=1"], []
    if view:
        w.append(COUNTED if view == "spend" else "not " + COUNTED)
    if month:
        w.append("substr(ts,1,7)=?"); a.append(month)
    for col, v in (("status", status), ("category", category), ("purpose", purpose), ("kind", kind)):
        if v:
            w.append("%s=?" % col); a.append(v)
    if card:
        w.append("coalesce(bank,'')||' '||coalesce(acct,'')=?"); a.append(card)
    if person:
        w.append("(person=? or id in (select txn from splits where person=?))"); a += [person, person]
    if q:
        w.append("(merchant like ? or note like ? or raw like ? or category like ?)"); a += ["%" + q + "%"] * 4
    return rows_to_txns(con, con.execute("select * from txns where %s order by ts desc, id desc limit ?" % " and ".join(w), a + [int(limit)]))


def summary(con, month):
    tx = find(con, month=month, view="spend", limit=100000)
    r = dict(month=month, mine=0, paid=0, others=0, untagged=0, by_category={}, by_purpose={}, by_card={})
    for t in tx:
        if t["kind"] in ("expense", "refund"):
            sign = -1 if t["kind"] == "refund" else 1
            r["mine"] += sign * t["mine"]
            if not t["person"]:
                r["paid"] += sign * t["amount"]
                r["others"] += sign * (t["amount"] - t["mine"])
                ck = ("%s %s" % (t["bank"] or "", t["acct"] or "")).strip() or t["method"] or "Cash"
                r["by_card"][ck] = r["by_card"].get(ck, 0) + sign * t["amount"]
            c, p = t["category"] or "Not tagged yet", t["purpose"] or "Not tagged yet"
            r["by_category"][c] = r["by_category"].get(c, 0) + sign * t["mine"]
            r["by_purpose"][p] = r["by_purpose"].get(p, 0) + sign * t["mine"]
            r["untagged"] += t["status"] == "new"
    r["left_out"] = con.execute("select count(*) from txns where substr(ts,1,7)=? and not " + COUNTED, (month,)).fetchone()[0]
    w = con.execute("select count(*), coalesce(sum(amount),0) from txns where substr(ts,1,7)=? and status='new' and grp='other'", (month,)).fetchone()
    r["waiting"], r["waiting_amount"] = w[0], w[1]
    r["silent_cards"] = silent_cards(con)
    y, m = map(int, month.split("-"))
    prev = "%04d-%02d" % ((y, m - 1) if m > 1 else (y - 1, 12))
    p = 0
    for t in find(con, month=prev, view="spend", limit=100000):
        if t["kind"] in ("expense", "refund"):
            p += t["mine"] * (-1 if t["kind"] == "refund" else 1)
    r["prev_mine"] = p
    return r


def silent_cards(con):
    """Cards whose bill was paid lately but whose spends never arrive by mail."""
    since = (datetime.now() - timedelta(days=75)).isoformat()
    return [r["k"] for r in con.execute(
        "select distinct bank||' '||acct k from txns b where kind='bill' and direction='credit' and coalesce(acct,'')<>'' and ts>? and not exists"
        " (select 1 from txns s where s.acct=b.acct and s.bank=b.bank and s.direction='debit' and s.ts>?)", (since, since))]


def tag_list(con):
    new = find(con, status="new", limit=5000)
    out = {"missing": fixed_missing(con), "shops": [t for t in new if t["grp"] == "shop"], "other": [t for t in new if t["grp"] == "other"], "money_in": [t for t in new if t["grp"] == "in"]}
    # Same amount out of one account and into another within a day and a half: probably the person's own.
    used = set()
    for t in out["other"]:
        for m in out["money_in"]:
            if m["id"] not in used and m["amount"] == t["amount"] and (m["bank"], m["acct"]) != (t["bank"], t["acct"]) and \
                    abs((datetime.fromisoformat(m["ts"]) - datetime.fromisoformat(t["ts"])).total_seconds()) <= 36 * 3600:
                t["twin"], m["twin"] = m["id"], t["id"]
                used.add(m["id"])
                break
    return out


def balances(con):
    """Positive: they owe you. Negative: you owe them."""
    bal = {r["name"]: 0 for r in con.execute("select name from people")}
    for t in find(con, status="done", limit=1000000):
        if t["kind"] in ("expense", "refund"):
            sign = -1 if t["kind"] == "refund" else 1
            if t["person"]:
                bal[t["person"]] = bal.get(t["person"], 0) - sign * t["mine"]
            else:
                for p, a in t["splits"].items():
                    bal[p] = bal.get(p, 0) + sign * a
        elif t["kind"] == "settlement" and t["person"]:
            bal[t["person"]] = bal.get(t["person"], 0) + (-t["amount"] if t["direction"] == "credit" else t["amount"])
    return bal


def state(con):
    cards = {r["key"]: r["name"] for r in con.execute("select * from cards")}
    seen = [("%s %s" % (r["bank"] or "", r["acct"] or "")).strip() for r in
            con.execute("select distinct bank, acct from txns where bank is not null order by bank, acct")]
    return dict(
        version=VERSION, demo=DEMO, mac=MAC, categories=CATEGORIES + getset(con, "my_categories", []), house=HOUSE, purposes=PURPOSES,
        accounts=[dict(r) for r in con.execute("select * from accounts order by added")],
        people=[dict(r) for r in con.execute("select * from people order by flatmate desc, name")],
        cards=[dict(key=k, name=cards.get(k, "")) for k in seen if k],
        months=[r[0] for r in con.execute("select distinct substr(ts,1,7) m from txns order by m desc")],
        fixed=getset(con, "fixed", []), own=getset(con, "own", {"names": [], "upis": [], "last4": []}), remind=getset(con, "remind", 9),
        yesterday=(datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"), backlog=con.execute("select count(*) from txns where why='Skipped backlog'").fetchone()[0],
        to_tag=con.execute("select count(*) from txns where status='new' and grp='shop'").fetchone()[0],
        to_look=con.execute("select count(*) from look where status='open'").fetchone()[0],
        rules=[dict(r) for r in con.execute("select * from rules order by mkey")],
        skipped=[dict(r) for r in con.execute("select * from skipped order by n desc")],
        house_shares=getset(con, "house_shares", {}), extra_domains=getset(con, "extra_domains", []),
        phone=dict(on=bool(getset(con, "phone_on", False)), pin=bool(getset(con, "pin")), url="http://%s:%d" % (lan_ip(), PHONE_PORT)),
        sync=dict(sync_state), today=datetime.now().strftime("%Y-%m-%d"))


# ---------------------------------------------------------------- changes
def clean_shares(con, tid, d, amount):
    names = {r["name"] for r in con.execute("select name from people")}
    sp = {str(p): int(a) for p, a in (d.get("splits") or {}).items() if int(a) > 0}
    for p in sp:
        if p not in names:
            raise Oops("Add %s under Settings, People first." % p)
    set_splits(con, tid, amount, amounts=sp)
    return sp


def save_txn(con, d):
    tid = d.get("id")
    old = con.execute("select * from txns where id=?", (tid,)).fetchone() if tid else None
    if tid and not old:
        raise Oops("This payment no longer exists.")
    base = dict(old) if old else {}
    amount = int(d["amount"]) if d.get("amount") is not None else base.get("amount", 0)
    if not 0 < amount < 10 ** 12:
        raise Oops("Enter an amount above zero.")
    kind = d.get("kind") or base.get("kind") or "expense"
    if kind not in KINDS:
        raise Oops("Unknown type of payment.")
    direction = d.get("direction") or base.get("direction") or ("credit" if kind in ("income", "refund") else "debit")
    if direction not in ("debit", "credit"):
        raise Oops("Unknown direction.")
    ts = (d.get("ts") or base.get("ts") or now())[:19]
    try:
        datetime.fromisoformat(ts)
    except ValueError:
        raise Oops("Pick a valid date.")
    if len(ts) == 10:
        ts += "T12:00:00"
    merchant = (str(d.get("merchant") or base.get("merchant") or "")).strip()[:80] or (d.get("category") or "Payment")
    person = d.get("person") if "person" in d else base.get("person")
    if person and not con.execute("select 1 from people where name=?", (person,)).fetchone():
        raise Oops("Add %s under Settings, People first." % person)
    if kind == "settlement" and not person:
        raise Oops("Choose who this settlement is with.")
    spend = kind in ("expense", "refund")
    category = (d.get("category") if "category" in d else base.get("category")) if spend else None
    purpose = (d.get("purpose") if "purpose" in d else base.get("purpose")) if spend else None
    note = str(d.get("note") if d.get("note") is not None else base.get("note") or "")[:300]
    if old:
        con.execute("update txns set ts=?,amount=?,direction=?,kind=?,merchant=?,category=?,purpose=?,note=?,person=?,status='done',why=null,known=1 where id=?",
                    (ts, amount, direction, kind, merchant, category, purpose, note, person, tid))
    else:
        tid = con.execute(
            "insert into txns(source,ts,amount,direction,kind,merchant,mkey,method,bank,acct,ref,category,purpose,note,person,status,created)"
            " values('manual',?,?,?,?,?,?,?,?,?,?,?,?,?,?,'done',?)",
            (ts, amount, direction, kind, merchant, merchant_key(merchant), d.get("method") or "Cash", d.get("bank"), d.get("acct"), d.get("ref"),
             category, purpose, note, person, now())).lastrowid
    if spend:
        if "splits" in d:
            clean_shares(con, tid, d, amount)
        elif old and amount != old["amount"]:
            keep = {r["person"]: r["amount"] * 100.0 / old["amount"] for r in con.execute("select * from splits where txn=?", (tid,))}
            set_splits(con, tid, amount, shares=keep)
    else:
        set_splits(con, tid, amount)
    if old and old["kind"] == "ignored" and kind != "ignored":
        con.execute("delete from rules where mkey in (?,?) and kind='ignored'", (old["mkey"], "in:" + (old["mkey"] or "")))
    also = 0
    if d.get("always") and spend and category:
        mk = (old["mkey"] if old else None) or merchant_key(merchant)
        shares = {r["person"]: round(r["amount"] * 100.0 / amount, 4) for r in con.execute("select * from splits where txn=?", (tid,))}
        con.execute("insert or replace into rules values(?,?,?,?,?)", (mk, category, purpose, json.dumps(shares), "expense"))
        rule = con.execute("select * from rules where mkey=?", (mk,)).fetchone()
        for r in con.execute("select id, amount, kind from txns where status='new' and mkey=? and kind in ('expense','refund')", (mk,)).fetchall():
            apply_rule(con, r["id"], r["amount"], r["kind"], rule)
            also += 1
    return {"id": tid, "also": also}


def ignore(con, ids, always=False, why="You ignored this"):
    n = 0
    for i in ids:
        r = con.execute("select * from txns where id=?", (int(i),)).fetchone()
        if not r:
            continue
        rows = [r]
        if always:
            key = rule_key(r["mkey"], "income" if r["direction"] == "credit" and r["kind"] != "refund" else "expense")
            con.execute("insert or replace into rules values(?,null,null,'{}','ignored')", (key,))
            rows += con.execute("select * from txns where status='new' and mkey=? and direction=? and id<>?", (r["mkey"], r["direction"], r["id"])).fetchall()
        for x in rows:
            con.execute("update txns set kind='ignored', status='done', why=? where id=?", ("You always ignore this" if always else why, x["id"]))
            set_splits(con, x["id"], x["amount"])
            n += 1
    return n


# ---------------------------------------------------------------- PIN for the phone
def pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 300000).hex()


tries = {"n": 0, "until": 0}


def login(con, pin):
    if time.time() < tries["until"]:
        raise Oops("Too many wrong PINs. Try again in %d minutes." % (int((tries["until"] - time.time()) / 60) + 1))
    p = getset(con, "pin")
    if not p or not hmac.compare_digest(pin_hash(str(pin)[:32], p["salt"]), p["hash"]):
        tries["n"] += 1
        if tries["n"] >= 5:
            tries.update(n=0, until=time.time() + 15 * 60)
        raise Oops("That PIN is not right.")
    tries["n"] = 0
    tok = secrets.token_urlsafe(32)
    con.execute("delete from sessions where made<?", (int(time.time()) - 60 * 86400,))
    con.execute("insert into sessions values(?,?)", (hashlib.sha256(tok.encode()).hexdigest(), int(time.time())))
    return tok


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))        # no packet is sent, this only picks the network card
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


phone_server = None


def phone(on):
    global phone_server
    if on and not phone_server:
        phone_server = ThreadingHTTPServer(("0.0.0.0", PHONE_PORT), PhoneHandler)
        threading.Thread(target=phone_server.serve_forever, daemon=True).start()
    elif not on and phone_server:
        phone_server.shutdown()
        phone_server.server_close()
        phone_server = None


# ---------------------------------------------------------------- backup
def backup_daily():
    folder = HOME / "backups"
    folder.mkdir(exist_ok=True)
    f = folder / ("kharcha-%s.db" % datetime.now().strftime("%Y-%m-%d"))
    if not f.exists():
        write_backup(f)
        for x in sorted(folder.glob("kharcha-*.db"))[:-14]:
            x.unlink()


def write_backup(path):
    a, b = db(), sqlite3.connect(str(path))
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()
    os.chmod(path, 0o600)


# ---------------------------------------------------------------- exports
def safe_cell(s):
    s = str(s or "").replace("\t", " ").replace("\n", " ")
    return "'" + s if s[:1] in "=+-@" else s


def export_csv(con, month):
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(["Date", "Time", "Paid to", "Amount", "My share", "Type", "Category", "For", "Split with", "Paid by", "Bank", "Card or account", "Method", "Note"])
    for t in find(con, month=month, view="spend", limit=1000000):
        w.writerow([t["ts"][:10], t["ts"][11:16], safe_cell(t["merchant"]), t["amount"] / 100.0, t["mine"] / 100.0, t["kind"], t["category"] or "", t["purpose"] or "",
                    "; ".join("%s %.2f" % (p, a / 100.0) for p, a in t["splits"].items()), t["person"] or "Me", t["bank"] or "", t["acct"] or "", t["method"] or "", safe_cell(t["note"])])
    return f.getvalue()


def export_mm(con, month):
    """Money Manager import layout: Date, Account, Category, Subcategory, Note, Amount, Income/Expense, Tag, Description."""
    names = {r["key"]: r["name"] for r in con.execute("select * from cards") if r["name"]}
    out = ["\t".join(["Date", "Account", "Category", "Subcategory", "Note", "Amount", "Income/Expense", "Tag", "Description"])]
    for t in reversed(find(con, month=month, limit=1000000)):
        if t["kind"] != "expense" or t["person"]:
            continue
        amt = t["mine"]
        if not amt:
            continue
        key = ("%s %s" % (t["bank"] or "", t["acct"] or "")).strip()
        d = t["ts"]
        out.append("\t".join([d[5:7] + "/" + d[8:10] + "/" + d[:4], safe_cell(names.get(key) or key or "Cash"), t["category"] or "Other", "", safe_cell(t["merchant"]),
                              "%.2f" % (amt / 100.0), "Expenses", t["purpose"] or "", safe_cell(t["note"])]))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- web
class Handler(BaseHTTPRequestHandler):
    remote = False
    server_version = "Kharcha"
    sys_version = ""

    def log_message(self, *a):
        pass

    def send(self, code, data, ctype="application/json", extra=None):
        body = data if isinstance(data, bytes) else data.encode() if isinstance(data, str) else json.dumps(data).encode()
        self.send_response(code)
        for k, v in {"Content-Type": ctype + ("; charset=utf-8" if "octet" not in ctype else ""), "Content-Length": str(len(body)), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
                                                "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}.items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, con):
        if not self.remote:
            # Stops a website from reaching this app through a trick domain name.
            return (self.headers.get("Host") or "").split(":")[0] in ("localhost", "127.0.0.1")
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get("kharcha")
        except Exception:
            c = None
        return bool(c and con.execute("select 1 from sessions where h=? and made>?",
                                      (hashlib.sha256(c.value.encode()).hexdigest(), int(time.time()) - 60 * 86400)).fetchone())

    def handle_req(self, fn):
        con = db()
        try:
            fn(con)
            con.commit()
        except Oops as e:
            con.rollback()
            self.send(400, {"error": str(e)})
        except sqlite3.OperationalError:
            con.rollback()
            self.send(503, {"error": "Kharcha is busy saving. Try again in a few seconds."})
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError, IndexError) as e:
            con.rollback()
            self.send(400, {"error": "Something in that form was not understood (%s)." % type(e).__name__})
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            con.close()

    def do_GET(self):
        self.handle_req(self.get)

    def do_POST(self):
        self.handle_req(self.post)

    def get(self, con):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.send(200, APP_HTML, "text/html")
        if not self.allowed(con):
            return self.send(401, {"error": "PIN needed", "pin": self.remote})
        month = q.get("month") if re.fullmatch(r"\d{4}-\d{2}", q.get("month", "")) else None
        if u.path == "/api/state":
            return self.send(200, state(con))
        if u.path == "/api/txns":
            keys = ("status", "q", "category", "purpose", "card", "kind", "person", "view")
            return self.send(200, find(con, month=month, limit=min(int(q.get("limit", 1000)), 5000), **{k: q.get(k) or None for k in keys}))
        if u.path == "/api/tag":
            return self.send(200, tag_list(con))
        if u.path == "/api/summary":
            return self.send(200, summary(con, month or datetime.now().strftime("%Y-%m")))
        if u.path == "/api/people":
            return self.send(200, balances(con))
        if u.path == "/api/look":
            return self.send(200, [dict(r, guess=json.loads(r["guess"] or "{}")) for r in
                                   con.execute("select * from look where status='open' order by ts desc limit 300")])
        if u.path in ("/api/export.csv", "/api/moneymanager.tsv"):
            mm = u.path.endswith("tsv")
            name = "%s-%s" % ("money-manager" if mm else "kharcha", month or "all")
            return self.send(200, export_mm(con, month) if mm else "\ufeff" + export_csv(con, month), "text/tab-separated-values" if mm else "text/csv",
                             {"Content-Disposition": 'attachment; filename="%s.%s"' % (name, "tsv" if mm else "csv")})
        if u.path == "/api/backup.db":
            fd, p = tempfile.mkstemp()
            os.close(fd)
            try:
                write_backup(p)
                data = Path(p).read_bytes()
            finally:
                os.unlink(p)
            return self.send(200, data, "application/octet-stream",
                             {"Content-Disposition": 'attachment; filename="kharcha-backup-%s.db"' % datetime.now().strftime("%Y-%m-%d")})
        return self.send(404, {"error": "Not found"})

    def post(self, con):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1000000:
            raise Oops("Too much text.")
        d = json.loads(self.rfile.read(n) or b"{}")
        # Another website cannot add this header, so it cannot press buttons here.
        if self.headers.get("X-Kharcha") != "1":
            return self.send(403, {"error": "Blocked"})
        p = self.path
        if p == "/api/login" and self.remote:
            tok = login(con, d.get("pin", ""))
            con.commit()
            return self.send(200, {"ok": True}, extra={"Set-Cookie": "kharcha=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=5184000" % tok})
        if not self.allowed(con):
            return self.send(401, {"error": "PIN needed", "pin": self.remote})
        if self.remote and p in ("/api/account", "/api/account/remove", "/api/phone"):
            raise Oops("For safety, Gmail accounts and phone access can only be changed on the computer Kharcha runs on.")
        fn = getattr(self, "p_" + p[5:].replace("/", "_"), None) if p.startswith("/api/") else None
        if not fn:
            return self.send(404, {"error": "Not found"})
        r = fn(con, d)
        con.commit()
        self.send(200, r if r is not None else {"ok": True})

    def p_txn(self, con, d):
        return save_txn(con, d)

    def p_txn_delete(self, con, d):
        con.execute("insert or ignore into gone select msg, ref, amount from txns where id=? and msg is not null", (int(d["id"]),))
        con.execute("delete from txns where id=?", (int(d["id"]),))

    def p_reread(self, con, d):
        """After a new bank or pattern is added: read again every mail that did not end up as a payment."""
        if not con.execute("select 1 from accounts").fetchone():
            raise Oops("Add a Gmail account first.")
        con.execute("delete from seen where msg not in (select msg from txns where msg is not null)"
                    " and msg not in (select msg from look where msg is not null) and msg not in (select msg from gone)")
        con.execute("delete from skipped")
        con.execute("update accounts set reread=1")
        con.commit()
        threading.Thread(target=sync_all, daemon=True).start()

    def p_quick(self, con, d):
        """One tap: mine, or shared with the house."""
        r = con.execute("select * from txns where id=? and kind in ('expense','refund')", (int(d["id"]),)).fetchone()
        if not r or not r["category"] or d["purpose"] not in ("Me", "House"):
            raise Oops("Open the payment to tag this one.")
        shares = house_shares(con, r["category"]) if d["purpose"] == "House" else {}
        return save_txn(con, {"id": r["id"], "purpose": d["purpose"], "splits": {p: int(round(r["amount"] * v / 100)) for p, v in shares.items()}})

    def p_ignore(self, con, d):
        return {"n": ignore(con, d["ids"], bool(d.get("always")), "Own transfer" if d.get("own") else "You ignored this")}

    def p_skip_older(self, con, d):
        ids = [r["id"] for r in con.execute("select id from txns where status='new' and ts<?", ((datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),))]
        return {"n": ignore(con, ids, why="Skipped backlog")}

    def p_unskip(self, con, d):
        con.execute("update txns set status='new', why=null, kind=case when direction='debit' then 'expense' else 'income' end where why='Skipped backlog'")
        reclassify(con)

    def p_own(self, con, d):
        cut = lambda s: [x.strip() for x in re.split(r"[,\n]", str(s)) if x.strip()][:30]
        last4 = cut(d.get("last4", ""))
        if any(not re.fullmatch(r"\d{4}", x) for x in last4):
            raise Oops("For account numbers, enter only the last 4 digits of each.")
        putset(con, "own", {"names": cut(d.get("names", "")), "upis": [x.lower() for x in cut(d.get("upis", ""))], "last4": last4})
        reclassify(con)

    def p_fixed(self, con, d):
        payee, cat = str(d["payee"]).strip()[:60], str(d["category"])
        if not any(len(w) > 2 for w in merchant_key(payee).split()):
            raise Oops("Enter the name you pay, as it shows in Google Pay.")
        if cat not in CATEGORIES + getset(con, "my_categories", []):
            raise Oops("Pick a category.")
        day = int(d.get("day") or 5)
        if not 1 <= day <= 28:
            raise Oops("Pick a day from 1 to 28.")
        ends = str(d.get("ends") or "").strip()
        if ends and not re.fullmatch(r"\d{4}", ends):
            raise Oops("For the UPI ID, enter only the 4 digits before the @, or leave it blank.")
        putset(con, "fixed", [f for f in getset(con, "fixed", []) if f["payee"] != payee] +
               [dict(payee=payee, category=cat, day=day, amount=max(0, int(d.get("amount") or 0)), skip=[], ends=ends)])
        reclassify(con)

    def p_fixed_remove(self, con, d):
        putset(con, "fixed", [f for f in getset(con, "fixed", []) if f["payee"] != d["payee"]])

    def p_fixed_skip(self, con, d):
        fx = getset(con, "fixed", [])
        for f in fx:
            if f["payee"] == d["payee"]:
                f["skip"] = [datetime.now().strftime("%Y-%m")]
        putset(con, "fixed", fx)

    def p_hunt(self, con, d):
        words_ = " ".join(re.findall(r"[A-Za-z0-9.,]+", str(d["text"])))[:60].strip()
        if len(words_) < 3:
            raise Oops("Enter a name or an amount, like Ramesh or 25000.")
        return hunt(con, words_)

    def p_remind(self, con, d):
        h = int(d["hour"])
        putset(con, "remind", h if 0 <= h < 24 else -1)

    def p_sync(self, con, d):
        if not con.execute("select 1 from accounts").fetchone() and not DEMO:
            raise Oops("Add a Gmail account first, under Settings.")
        threading.Thread(target=sync_all, daemon=True).start()

    def p_account(self, con, d):
        addr = str(d["email"]).strip().lower()
        pw = re.sub(r"\s", "", str(d["password"]))
        if DEMO:
            raise Oops("This is the demo. Start the real app to add Gmail.")
        if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", addr):
            raise Oops("That does not look like an email address.")
        if not re.fullmatch(r"[A-Za-z]{16}", pw):
            raise Oops("An app password is 16 letters, like 'abcd efgh ijkl mnop'. Create one at myaccount.google.com/apppasswords.")
        c = imap_open(addr, pw)
        c.logout()
        pw_set(addr, pw)
        con.execute("insert into accounts(email,added,backfill) values(?,?,?) on conflict(email) do update set last_error=null",
                    (addr, now(), max(1, min(int(d.get("days") or 90), 730))))
        con.commit()
        threading.Thread(target=sync_all, daemon=True).start()

    def p_account_remove(self, con, d):
        pw_del(d["email"])
        con.execute("delete from accounts where email=?", (d["email"],))
        if d.get("payments"):
            (HOME / "backups").mkdir(exist_ok=True)
            write_backup(HOME / ("backups/before-removing-gmail-%s.db" % datetime.now().strftime("%Y-%m-%d-%H%M%S")))
            con.execute("delete from txns where account=?", (d["email"],))
            con.execute("delete from look where msg in (select msg from seen where account=?)", (d["email"],))
            con.execute("delete from seen where account=?", (d["email"],))
        if con.execute("select 1 from accounts where reread=1").fetchone():
            con.commit()
            threading.Thread(target=sync_all, daemon=True).start()

    def p_person(self, con, d):
        name = str(d["name"]).strip()[:40]
        if not name:
            raise Oops("Enter a name.")
        if d.get("keep"):
            con.execute("insert or ignore into people values(?,0)", (name,))
        else:
            con.execute("insert into people values(?,?) on conflict(name) do update set flatmate=excluded.flatmate", (name, int(bool(d.get("flatmate")))))

    def p_person_remove(self, con, d):
        if con.execute("select 1 from splits where person=? union select 1 from txns where person=?", (d["name"], d["name"])).fetchone():
            raise Oops("%s is part of some payments, so the name has to stay." % d["name"])
        con.execute("delete from people where name=?", (d["name"],))

    def p_house_shares(self, con, d):
        out = {}
        for cat, s in d["shares"].items():
            s = {str(p): float(v) for p, v in s.items() if float(v) > 0}
            if sum(s.values()) > 100.001:
                raise Oops("Shares for %s add up to more than 100%%." % ("the house" if cat == "*" else cat))
            out[cat] = s
        putset(con, "house_shares", out)
        # Monthly payments that were tagged by themselves before any share was set.
        for r in con.execute("select id, amount, category from txns where known=2 and purpose='House' and status='done' and id not in (select txn from splits)").fetchall():
            set_splits(con, r["id"], r["amount"], shares=house_shares(con, r["category"]))
        # Refresh suggestions that nobody has confirmed yet.
        reclassify(con)

    def p_category(self, con, d):
        name = str(d["name"]).strip()[:40]
        mine = getset(con, "my_categories", [])
        if name and name not in CATEGORIES + mine:
            putset(con, "my_categories", mine + [name])

    def p_card(self, con, d):
        con.execute("insert or replace into cards values(?,?)", (d["key"], str(d["name"]).strip()[:40]))

    def p_rule_remove(self, con, d):
        con.execute("delete from rules where mkey=?", (d["mkey"],))

    def p_domain(self, con, d):
        dom = str(d["domain"]).strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", dom) or dom in ("gmail.com", "googlemail.com"):
            raise Oops("Enter the part after @ in the bank's address, like alerts.mybank.in.")
        putset(con, "extra_domains", sorted(set(getset(con, "extra_domains", []) + [dom])))

    def p_domain_remove(self, con, d):
        putset(con, "extra_domains", [x for x in getset(con, "extra_domains", []) if x != d["domain"]])

    def p_look_done(self, con, d):
        con.execute("update look set status='done', text='' where id=?", (int(d["id"]),))

    def p_paste(self, con, d):
        text = str(d["text"])[:3000]
        first = text.upper()
        bank = next((b for w, b in (("HDFC", "HDFC"), ("ICICI", "ICICI"), ("AXIS", "Axis"), ("SBI", "SBI"), ("HSBC", "HSBC"), ("KOTAK", "Kotak"),
                                    ("BOB", "Bank of Baroda"), ("BARODA", "Bank of Baroda"), ("JUPITER", "Jupiter"), ("YES BANK", "Yes Bank")) if w in first), "Bank")
        kind, out = read_alert(bank, "", text, datetime.now())
        if kind == "skip":
            raise Oops("There is no completed payment in that message.")
        if kind == "txn" and is_copy(con, out):
            raise Oops("This payment is already in your list.")
        return out

    def p_phone(self, con, d):
        if d.get("pin"):
            if not re.fullmatch(r"\d{6,12}", str(d["pin"])):
                raise Oops("Use a PIN of 6 to 12 digits.")
            salt = secrets.token_hex(16)
            putset(con, "pin", {"salt": salt, "hash": pin_hash(str(d["pin"]), salt)})
            con.execute("delete from sessions")
        if d.get("on") and not getset(con, "pin"):
            raise Oops("Set a PIN first.")
        putset(con, "phone_on", bool(d.get("on")))
        con.commit()
        try:
            phone(bool(d.get("on")))
        except OSError as e:
            raise Oops("Could not open phone access: %s" % e)


class PhoneHandler(Handler):
    remote = True


# ---------------------------------------------------------------- Claude (optional)
def _tool(name, desc, props, required=()):
    return {"name": name, "description": desc, "inputSchema": {"type": "object", "properties": props, "required": list(required)}}


MONTH = {"type": "string", "description": "YYYY-MM"}
TOOLS = [
    _tool("month_summary", "Totals for one month: my own share of spending, by category, by who it was for, by card. Rupees.", {"month": MONTH}, ["month"]),
    _tool("list_payments", "List payments. status 'new' means not tagged yet. Amounts in rupees; 'mine' is my own share after splitting.",
          {"month": MONTH, "status": {"type": "string", "enum": ["new", "done"]}, "search": {"type": "string"}, "category": {"type": "string"},
           "limit": {"type": "integer"}}),
    _tool("tag_payment", "Set the category and who a payment was for. Ask the person when unsure; do not guess gifts or splits.",
          {"id": {"type": "integer"}, "category": {"type": "string"}, "purpose": {"type": "string", "enum": PURPOSES}, "note": {"type": "string"},
           "shares_percent": {"type": "object", "description": "Percent each other person owes, e.g. {\"Flatmate\": 50}. Omit to leave as is."},
           "always": {"type": "boolean", "description": "Do the same for this merchant from now on"}}, ["id", "category", "purpose"]),
    _tool("who_owes_whom", "Balance with each person. Positive: they owe me.", {}),
    _tool("options", "Valid categories, purposes and people's names.", {}),
]


def rupees(o):
    if isinstance(o, dict):
        return {k: (v / 100.0 if k in ("amount", "mine", "paid", "others", "prev_mine", "waiting_amount") else
                    {a: b / 100.0 for a, b in v.items()} if k in ("splits", "by_category", "by_purpose", "by_card") else v) for k, v in o.items()}
    return [rupees(x) for x in o]


def tool_call(con, name, a):
    if name == "month_summary":
        if not re.fullmatch(r"\d{4}-\d{2}", a["month"]):
            raise Oops("month must be YYYY-MM")
        return rupees(summary(con, a["month"]))
    if name == "list_payments":
        t = find(con, view="spend", month=a.get("month"), status=a.get("status"), q=a.get("search"), category=a.get("category"), limit=max(1, min(int(a.get("limit") or 50), 300)))
        return rupees([{k: x[k] for k in ("id", "ts", "merchant", "amount", "mine", "kind", "direction", "category", "purpose", "note", "splits", "person", "bank", "method", "status")} for x in t])
    if name == "tag_payment":
        cats = CATEGORIES + getset(con, "my_categories", [])
        if a["category"] not in cats or a["purpose"] not in PURPOSES:
            raise Oops("Use a category and purpose from the options tool.")
        r = con.execute("select amount, kind from txns where id=?", (int(a["id"]),)).fetchone()
        if not r:
            raise Oops("No payment with that id.")
        if r["kind"] not in ("expense", "refund"):
            raise Oops("Only spending can be tagged.")
        d = dict(id=int(a["id"]), category=a["category"], purpose=a["purpose"], always=bool(a.get("always")))
        if a.get("note") is not None:
            d["note"] = a["note"]
        if a.get("shares_percent") is not None:
            d["splits"] = {p: int(round(r["amount"] * float(v) / 100)) for p, v in a["shares_percent"].items()}
        return save_txn(con, d)
    if name == "who_owes_whom":
        return {k: v / 100.0 for k, v in balances(con).items()}
    if name == "options":
        return dict(categories=CATEGORIES + getset(con, "my_categories", []), purposes=PURPOSES, people=[r["name"] for r in con.execute("select name from people")])
    raise Oops("Unknown tool")


def mcp():
    """Lets the Claude desktop app ask questions. Never exposes mail text or Gmail passwords."""
    init()
    for line in sys.stdin:
        try:
            q = json.loads(line)
        except ValueError:
            continue
        if "id" not in q:
            continue
        m, p = q.get("method"), q.get("params") or {}
        r = {"jsonrpc": "2.0", "id": q["id"]}
        if m == "initialize":
            r["result"] = {"protocolVersion": p.get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}}, "serverInfo": {"name": "kharcha", "version": VERSION}}
        elif m == "tools/list":
            r["result"] = {"tools": TOOLS}
        elif m == "tools/call":
            con = db()
            try:
                out, err = tool_call(con, p.get("name"), p.get("arguments") or {}), False
                con.commit()
            except (Oops, KeyError, ValueError, TypeError, AttributeError) as e:
                con.rollback()
                out, err = {"error": str(e)}, True
            finally:
                con.close()
            r["result"] = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}], "isError": err}
        elif m == "ping":
            r["result"] = {}
        else:
            r["error"] = {"code": -32601, "message": "Not supported"}
        sys.stdout.write(json.dumps(r) + "\n")
        sys.stdout.flush()


CLAUDE_CONFIG = Path(os.environ.get("KHARCHA_CLAUDE_CONFIG") or Path.home() / "Library/Application Support/Claude/claude_desktop_config.json")


def connect_claude(on=True):
    conf = {}
    if CLAUDE_CONFIG.exists():
        try:
            conf = json.loads(CLAUDE_CONFIG.read_text() or "{}")
        except ValueError:
            sys.exit("Claude's settings file is not valid JSON, so nothing was changed: %s" % CLAUDE_CONFIG)
        shutil.copy(str(CLAUDE_CONFIG), str(CLAUDE_CONFIG) + ".before-kharcha")
    s = conf.setdefault("mcpServers", {})
    if on:
        if not (HOME / "kharcha.py").exists():
            sys.exit("Run the install step first.")
        s["kharcha"] = {"command": sys.executable, "args": [str(HOME / "kharcha.py"), "mcp"]}
    else:
        s.pop("kharcha", None)
    CLAUDE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CLAUDE_CONFIG.write_text(json.dumps(conf, indent=2))
    print("Connected. Quit and reopen the Claude desktop app." if on else "Disconnected. Quit and reopen the Claude desktop app.")


# ---------------------------------------------------------------- start, install, remove
def remind():
    """One Mac notification a day."""
    con = db()
    try:
        h, today = getset(con, "remind", 9), datetime.now().strftime("%Y-%m-%d")
        if not MAC or TESTING or h < 0 or datetime.now().hour < h or getset(con, "reminded") == today:
            return
        n = con.execute("select count(*) from txns where status='new' and grp='shop' and ts<?", (today,)).fetchone()[0]
        putset(con, "reminded", today)
        con.commit()
    finally:
        con.close()
    if n:
        subprocess.run(["/usr/bin/osascript", "-e", 'display notification "%d payment%s to tag. Open localhost:%d" with title "Kharcha"' % (n, "" if n == 1 else "s", PORT)],
                       capture_output=True)


def loop():
    while True:
        try:
            backup_daily()
        except (OSError, sqlite3.Error):
            pass
        for job in (sync_all, remind):
            try:
                job()
            except Exception as e:
                print(job.__name__, repr(e), file=sys.stderr, flush=True)
        time.sleep(SYNC_EVERY)


def serve(open_it=True):
    init()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        if open_it:
            webbrowser.open("http://localhost:%d" % PORT)
        sys.exit("Kharcha is already running: http://localhost:%d" % PORT)
    con = db()
    if getset(con, "phone_on"):
        try:
            phone(True)
        except OSError:
            pass
    con.close()
    if not DEMO:
        threading.Thread(target=loop, daemon=True).start()
    print("Kharcha is running at http://localhost:%d (Ctrl+C to stop)" % PORT, flush=True)
    if open_it:
        webbrowser.open("http://localhost:%d" % PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def plist_path():
    return Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")


def install():
    if not MAC:
        sys.exit("Install works on a Mac only for now. On other systems, start it by hand: python3 kharcha.py")
    subprocess.run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True)
    time.sleep(1)
    init()
    if "--rent" in sys.argv[2:-1]:
        con = db()
        at = sys.argv.index("--rent")
        name, amount = sys.argv[at + 1].strip(), (sys.argv[at + 2:at + 3] or ["0"])[0].replace(",", "")
        ends = (sys.argv[at + 3:at + 4] or [""])[0]
        ends = ends if re.fullmatch(r"\d{4}", ends) else ""
        amount = int(round(float(amount) * 100)) if re.fullmatch(r"\d+(\.\d+)?", amount) else 0
        fx = [f for f in getset(con, "fixed", []) if f["category"] != "Rent"]
        putset(con, "fixed", fx + [dict(payee=name, category="Rent", day=5, amount=amount, skip=[], ends=ends)])
        if "--me" in sys.argv[2:-1]:
            own = getset(con, "own", {"names": [], "upis": [], "last4": []})
            for n in sys.argv[sys.argv.index("--me") + 1].split(","):
                if n.strip() and n.strip() not in own["names"]:
                    own["names"].append(n.strip())
            putset(con, "own", own)
        reclassify(con)
        con.commit()
        con.close()
    me, target = Path(__file__).resolve(), HOME / "kharcha.py"
    if me != target.resolve():
        shutil.copy(str(me), str(target))
    dom = "gui/%d" % os.getuid()
    subprocess.run(["launchctl", "bootout", dom + "/" + LABEL], capture_output=True)
    plist_path().parent.mkdir(parents=True, exist_ok=True)
    with open(plist_path(), "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [sys.executable, str(target), "background"], "RunAtLoad": True, "KeepAlive": True,
                       "ProcessType": "Background", "StandardErrorPath": str(HOME / "log.txt"), "StandardOutPath": "/dev/null"}, f)
    r = None
    for _ in range(5):
        time.sleep(1)
        r = subprocess.run(["launchctl", "bootstrap", dom, str(plist_path())], capture_output=True, text=True)
        if r.returncode == 0:
            break
    if r.returncode:
        sys.exit("macOS would not start it: %s\nYou can still run it by hand: python3 kharcha.py" % r.stderr.strip())
    time.sleep(2)
    webbrowser.open("http://localhost:%d" % PORT)
    print("Installed. Kharcha now starts with your Mac: http://localhost:%d" % PORT)


def uninstall():
    if MAC:
        subprocess.run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True)
        if plist_path().exists():
            plist_path().unlink()
    print("Stopped, and it will not start again. Your data is still in: %s" % HOME)
    print("To erase everything, remove the Gmail accounts inside the app first, then delete that folder.")


def restore(path):
    """Put a downloaded backup in place of the current data. The current data is kept as a copy first."""
    src = Path(path).expanduser()
    if not src.is_file():
        sys.exit("No such file: %s" % src)
    try:
        a = sqlite3.connect(str(src))
        good = a.execute("pragma integrity_check").fetchone()[0] == "ok"
        tables = {r[0] for r in a.execute("select name from sqlite_master where type='table'")}
        version = a.execute("pragma user_version").fetchone()[0]
    except sqlite3.DatabaseError:
        sys.exit("That file is not a Kharcha backup.")
    if not good or not {"txns", "accounts", "settings"} <= tables:
        sys.exit("That file is not a Kharcha backup.")
    if version > 4:
        sys.exit("That backup is from a newer Kharcha. Update this one first.")
    job = MAC and not TESTING and plist_path().exists()
    if job:
        subprocess.run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LABEL)], capture_output=True)
        time.sleep(2)
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            sys.exit("Kharcha is still running. Stop it, then run restore again.")
    init()
    (HOME / "backups").mkdir(exist_ok=True)
    write_backup(HOME / ("backups/before-restore-%s.db" % datetime.now().strftime("%Y-%m-%d-%H%M%S")))
    b = db()
    a.backup(b)
    b.close()
    a.close()
    init()
    if job:
        subprocess.run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), str(plist_path())], capture_output=True)
    print("Restored. Backups never hold Gmail passwords, so on a new computer add your Gmail again under Settings.")


def demo_data():
    """Invented payments, in a throwaway folder."""
    import random
    rnd = random.Random(7)
    con = db()
    con.execute("insert or ignore into people values('Rohan',1)")
    con.execute("insert or ignore into people values('Priya',0)")
    putset(con, "house_shares", {"*": {"Rohan": 50}, "Rent": {"Rohan": 40}})
    con.execute("insert or ignore into accounts(email,added,backfill,last_sync) values('you@gmail.com',?,90,?)", (now(), now()))
    for k, n in (("Axis 4567", "Axis Atlas"), ("HSBC 1357", "HSBC Live+"), ("HDFC 4321", "Swiggy HDFC"), ("SBI Card 4937", "PhonePe SBI")):
        con.execute("insert or replace into cards values(?,?)", (k, n))
    axis = "Transaction Amount: INR %s Merchant Name: %s Axis Bank Credit Card No. XX4567 Date & Time: {d}, {t} IST Available Limit"
    hsbc = "your HSBC Credit Card xx1357 was used for a transaction of INR %s at %s on {d}."
    hdfc = "Rs.%s is debited from your HDFC Bank Credit Card ending 4321 towards %s on {d} at {t}."
    sbi = "Rs.%s spent on your SBI Credit Card ending 4937 at %s on {d}."
    kotak = "You have successfully made a UPI payment of Rs. %s towards %s through the Kotak811 App."
    fixed = [(3, kotak, "42000", "SURESH REDDY", "Kotak"), (4, kotak, "3500", "LAKSHMI K", "Kotak"), (6, hsbc, "2140", "BESCOM", "HSBC"), (7, sbi, "1179", "ACT FIBERNET", "SBI Card"),
             (2, kotak, "10000", "SUNITA DEVI", "Kotak"), (9, hsbc, "649", "NETFLIX COM", "HSBC")]
    often = [(hdfc, "SWIGGY", "HDFC", 220, 780, 7), (hdfc, "SWIGGY INSTAMART", "HDFC", 180, 950, 6), (axis, "UBER INDIA", "Axis", 120, 640, 6), (sbi, "BLINKIT", "SBI Card", 150, 1200, 5),
             (hsbc, "AMAZON PAY INDIA", "HSBC", 300, 3800, 3), (kotak, "MANJUNATH VEGETABLES", "Kotak", 60, 420, 4), (axis, "THIRD WAVE COFFEE", "Axis", 240, 620, 3),
             (axis, "INDIGO", "Axis", 4800, 9200, 1), (sbi, "FERNS N PETALS", "SBI Card", 900, 1900, 1), (axis, "TRUFFLES HSR", "Axis", 700, 2300, 2)]
    today = datetime.now()
    n = 0
    for back in (2, 1, 0):
        y, m = today.year, today.month - back
        if m < 1:
            y, m = y - 1, m + 12
        plan = [(day, tp, amt, who, b) for day, tp, amt, who, b in fixed]
        for tp, who, b, lo, hi, times in often:
            plan += [(rnd.randint(1, 28), tp, str(rnd.randint(lo, hi)), who, b) for _ in range(times)]
        for day, tp, amt, who, b in plan:
            d = datetime(y, m, day, rnd.randint(8, 22), rnd.randint(0, 59), rnd.randint(0, 59))
            if d > today:
                continue
            text = (tp % (amt, who)).replace("{d}", d.strftime("%d-%m-%Y")).replace("{t}", d.strftime("%H:%M:%S"))
            k, o = read_alert(b, "Alert", text, d)
            n += 1
            tid = add_txn(con, o, "demo%d" % n, "gmail", "you@gmail.com")
            if tid and (back or d < today - timedelta(days=4)):
                tag = {"Suresh Reddy": ("Rent", "House", {"Rohan": 40}), "Lakshmi K": ("House help", "House", {"Rohan": 50}), "Sunita Devi": ("Family support", "Family", {}),
                       "Manjunath Vegetables": ("Groceries", "House", {"Rohan": 50}), "Truffles Hsr": ("Eating out", "Friends", {"Priya": 50})}.get(o["merchant"])
                if tag:
                    con.execute("update txns set category=?, purpose=? where id=?", (tag[0], tag[1], tid))
                    set_splits(con, tid, o["amount"], shares=tag[2])
                con.execute("update txns set status='done' where id=?", (tid,))
    putset(con, "fixed", [dict(payee="Suresh Reddy", category="Rent", day=3, amount=0, skip=[]), dict(payee="Meera Society Office", category="Maintenance", day=5, amount=250000, skip=[])])
    putset(con, "own", {"names": ["Asha Rao"], "upis": [], "last4": []})
    y = today - timedelta(days=1)
    upi = "Rs.%s has been debited from account **7788 to VPA %s on {d}. Your UPI transaction reference number is 6324159870{n}."
    got = "Rs.%s is successfully credited to your account **7788 by VPA %s on {d}. Your UPI transaction reference number is 6324159870{n}."
    for i, (b, tp, x) in enumerate([("HDFC", hdfc, ("486", "SWIGGY")), ("SBI Card", sbi, ("742", "BLINKIT")), ("HSBC", hsbc, ("1299", "AMAZON PAY INDIA")), ("Axis", axis, ("318", "ZOMATO")),
                                    ("HDFC", upi, ("18000", "cred.club@axisb CRED")), ("HDFC", upi, ("25000", "asha@okicici ASHA RAO")), ("HDFC", upi, ("5000", "groww.brk@validhdfc GROWW")),
                                    ("HDFC", upi, ("1500", "ramu@ybl RAMESH KUMAR")), ("HDFC", got, ("5000", "sunita@oksbi SUNITA DEVI")), ("HDFC", got, ("650", "priya@okaxis PRIYA S"))]):
        text = (tp % x).replace("{d}", y.strftime("%d-%m-%Y")).replace("{t}", "%02d:15:00" % (10 + i)).replace("{n}", "%02d" % i)
        add_txn(con, read_alert(b, "Alert", text, y)[1], "demo-y%d" % i, "gmail", "you@gmail.com")
    save_txn(con, dict(kind="settlement", direction="credit", person="Rohan", amount=1500000, merchant="Rohan", method="UPI", ts=(today - timedelta(days=20)).isoformat()[:19]))
    con.commit()
    con.close()


def main():
    global DEMO, HOME
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "install":
        install()
    elif a == "uninstall":
        uninstall()
    elif a == "restore" and len(sys.argv) > 2:
        restore(sys.argv[2])
    elif a == "mcp":
        mcp()
    elif a in ("connect-claude", "disconnect-claude"):
        connect_claude(a.startswith("connect"))
    elif a == "demo":
        DEMO = True
        with tempfile.TemporaryDirectory() as t:
            HOME = Path(t)
            init()
            demo_data()
            serve("--quiet" not in sys.argv)
    elif a in ("", "background"):
        serve(open_it=(a == ""))
    else:
        print("Use one of: install, uninstall, demo, restore <backup file>, connect-claude, disconnect-claude")


if __name__ == "__main__":
    main()
