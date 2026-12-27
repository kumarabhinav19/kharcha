#!/usr/bin/env python3
"""Kharcha: a private expense tracker that reads bank alert mails from your own Gmail, on your own Mac.

  python3 kharcha.py demo             try it with invented payments
  python3 kharcha.py install          start it now and every time the Mac starts
  python3 kharcha.py uninstall        stop it (your data stays)
  python3 kharcha.py connect-claude   let the Claude desktop app answer questions about it (optional)

It talks only to imap.gmail.com. No other server, no analytics, no extra packages.
Free to use, change and share (MIT licence).
"""
# ---------------------------------------------------------------- alert reader
import re, html as _html
from datetime import datetime, timedelta

# Only mail from these domains is ever read. A look-alike such as
# hdfcbank-secure.com does not match.
BANK_DOMAINS = {
    "hdfcbank.net": "HDFC", "hdfcbank.com": "HDFC", "hdfcbank.bank.in": "HDFC", "hdfc.bank.in": "HDFC",
    "icicibank.com": "ICICI", "icici.bank.in": "ICICI",
    "axisbank.com": "Axis", "axis.bank.in": "Axis",
    "sbicard.com": "SBI Card", "sbi.co.in": "SBI", "sbi.bank.in": "SBI",
    "hsbc.co.in": "HSBC", "hsbc.bank.in": "HSBC",
    "kotak.com": "Kotak", "kotak.bank.in": "Kotak",
    "bankofbaroda.com": "Bank of Baroda", "bankofbaroda.co.in": "Bank of Baroda", "bankofbaroda.in": "Bank of Baroda",
    "bankofbaroda.bank.in": "Bank of Baroda", "bobcard.co.in": "BOBCARD", "bobcard.in": "BOBCARD",
    "jupiter.money": "Jupiter", "csb.co.in": "Jupiter", "csb.bank.in": "Jupiter",
    "yesbank.in": "Yes Bank", "yes.bank.in": "Yes Bank",
    "aubank.in": "AU Bank", "au.bank.in": "AU Bank", "gokiwi.in": "Kiwi",
}


def bank_for(sender, extra=None):
    hits = re.findall(r"@([A-Za-z0-9.-]+)", sender or "")
    if not hits:
        return None
    host = hits[-1].lower().strip(".")      # the real address is the last one, not the display name
    table = dict(BANK_DOMAINS)
    table.update(extra or {})
    for d, b in table.items():
        if host == d or host.endswith("." + d):
            return b
    return None


def to_text(s):
    s = s or ""
    if re.search(r"<(html|body|table|div|p|td|br|span)\b", s, re.I):
        s = re.sub(r"(?is)<(style|script|head|title)\b.*?</\1>", " ", s)
        s = re.sub(r"(?s)<!--.*?-->", " ", s)
        s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff\u00ad\u034f]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r" ([.,;])(?=\s|$)", r"\1", s)


AMT = r"(?P<cur>Rs\.?|INR|₹|(?-i:[A-Z]{3}))\s*(?P<amt>[\d,]*\.?\d+)"
DATE = (r"(?P<date>\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[-/ ]?[A-Za-z]{3,9}[-/, ]*\d{2,4}"
        r"|[A-Za-z]{3,9} \d{1,2}, ?\d{4})")
TIME = r"(?:[, :]*(?:at )?(?P<time>\d{1,2}:\d{2}(?::\d{2})?(?: ?[ap]\.?m\b\.?)?))?"
ACC = r"(?:ending |with |in |no\.? |number )*\(?(?:ending )?[*xX.]*\s?(?P<acct>\d{3,16})\)?"
M = r"(?P<m>.{1,90}?)"
BE = r"(?:has been|is|was|have been)"
ACN = r"(?:Bank Account|account|a/c|acct\.?)"
D, C = "debit", "credit"


def _p(name, rx, d, kind, method):
    return (name, re.compile(rx, re.I), d, kind, method)


PATTERNS = [
    # ---- card spends
    _p("card_debited", AMT + rf" {BE} debited from your .{{0,30}}?Credit Card {ACC} towards {M} on {DATE}{TIME}", D, "expense", "Credit card"),
    _p("rupay_upi", AMT + rf" {BE} debited from your .{{0,30}}?Credit Card {ACC} Paid to {M} Date: ?{DATE}", D, "expense", "Card UPI"),
    _p("card_using", rf"using (?:your )?.{{0,25}}?(?P<ct>Credit |Debit )?Card {ACC} for {AMT} at {M} on {DATE}{TIME}", D, "expense", "Card"),
    _p("card_used_info", rf"Card {ACC} has been used for a transaction of {AMT} on {DATE}{TIME}\.? Info: ?{M}(?:\. |\.$|$)", D, "expense", "Credit card"),
    _p("card_used_pay", rf"Card {ACC} ?,? ?has been used for {AMT} for payment to {M} on {DATE}{TIME}", D, "expense", "Credit card"),
    _p("card_used_at", rf"(?P<ct>Credit |Debit )?Card {ACC} (?:was|has been) used for (?:a transaction of )?{AMT} at {M} on {DATE}{TIME}", D, "expense", "Card"),
    _p("spent_on_card", AMT + rf" (?:was |has been |is )?spent (?:on|using|from) (?:your )?.{{0,30}}?Card {ACC} (?:at|on) {M}(?P<viaupi> via UPI)? on {DATE}{TIME}", D, "expense", "Credit card"),
    _p("sms_card", AMT + rf" spent using .{{0,20}}?Card {ACC} on {DATE}{TIME} (?:on|at) {M}(?:\. |$)", D, "expense", "Credit card"),
    _p("sms_card_hdfc", rf"Spent {AMT} On .{{0,20}}?Card {ACC} At {M} On {DATE}{TIME}", D, "expense", "Credit card"),
    _p("card_table", rf"Transaction Amount:? {AMT} Merchant Name:? {M} Axis Bank (?P<ct>Credit |Debit )?Card No\.?:? {ACC} Date (?:&|and) Time:? {DATE}{TIME}", D, "expense", "Credit card"),
    _p("kotak_card", AMT + rf" spent (?:at|on) {M} on {DATE}{TIME} using your .{{0,20}}?(?P<ct>Credit |Debit )Card {ACC}", D, "expense", "Credit card"),
    _p("card_then_spent", rf"Card no\.? {ACC}.{{0,40}}? {AMT} spent (?:at|on) {M} on {DATE}{TIME}", D, "expense", "Credit card"),
    _p("kotak_pos", rf"Your transaction of {AMT} (?:at|on) {M} using .{{0,20}}?(?P<ct>Debit |Credit )Card {ACC} on {DATE}{TIME}", D, "expense", "Card"),
    _p("bobcard", rf"using your BOBCARD {ACC} for a transaction of {AMT} at {M} on {DATE}{TIME}", D, "expense", "Credit card"),
    _p("debit_card_buy", rf"purchase of {AMT} has been made using your Debit Card linked to .{{0,20}}?{ACN} {ACC} on {DATE}{TIME}\.? Info: ?{M}(?:\. |$)", D, "expense", "Debit card"),
    # ---- UPI and account debits
    _p("upi_debit", AMT + rf" {BE} debited from (?:your )?(?:.{{0,12}}?){ACN} ?{ACC} (?:to|towards) VPA (?P<vpa>\S+?)(?: ?\((?P<n2>[^)]*)\)| (?P<n1>.{{1,70}}?))? on {DATE}", D, "expense", "UPI"),
    _p("upi_debit_sms", AMT + rf" (?:{BE} )?debited from (?:your )?{ACN} ?{ACC} on {DATE} to VPA (?P<vpa>[^\s(]+)", D, "expense", "UPI"),
    _p("sent_sms", rf"Sent {AMT} From .{{0,20}}?{ACN} ?{ACC} To {M} On {DATE}", D, "expense", "UPI"),
    _p("hsbc_upi", AMT + rf" {BE} debited from your {ACN} {ACC} on {DATE} for UPI payment to {M}(?:\. |$)", D, "expense", "UPI"),
    _p("acct_debit", rf"{ACN} {ACC} {BE} debited (?:for|with|by) {AMT} on {DATE}{TIME} (?:towards|to) {M}(?: via (?P<rail>\w+))?(?:\. |$)", D, "expense", "Bank transfer"),
    _p("icici_debit", rf"(?:Acct|Account) {ACC} (?:{BE} )?debited (?:for|with) {AMT} on {DATE} ?[;&] ?{M} credited", D, "expense", "UPI"),
    _p("online_pay", rf"You have made an online (?P<rail>\w+ )?payment of {AMT} towards {M}(?: on {DATE}{TIME})? from your .{{0,40}}?(?:Account|a/c) (?:no\.? )?[*xX]*(?P<acct>\d{{3,16}})", D, "expense", "Net banking"),
    _p("axis_kv", rf"Amount (?P<dc>Debited|Credited):? {AMT} Account Number:? {ACC} Date (?:&|and) Time:? {DATE}{TIME}(?: IST)? Transaction Info:? {M}(?: If this| If you| Call |$)", D, "expense", "Bank"),
    _p("axis_account", rf"A/c no\. {ACC} has been (?P<dc>debited|credited) with {AMT} on {DATE}{TIME}(?: IST)? by {M}\.? ?(?:To check|Should|$)", D, "expense", "Bank"),
    _p("axis_sms", AMT + rf" (?P<dc>debited|credited) A/c no\. {ACC} {DATE}{TIME}(?: IST)? {M}(?: Not you| ?- Axis| Axis Bank|$)", D, "expense", "Bank"),
    _p("jupiter_upi", rf"You paid {AMT} Paid to {M} Date {DATE}{TIME}", D, "expense", "UPI"),
    _p("kotak_upi", rf"successfully made a UPI payment of {AMT} towards {M} through", D, "expense", "UPI"),
    _p("bob_dr", AMT + rf" Dr\.? from A/C {ACC} and Cr\.? to {M}(?:\. |$)", D, "expense", "UPI"),
    _p("atm", AMT + rf" (?:{BE} )?withdrawn (?:from (?:your )?{ACN} ?{ACC} .{{0,60}}?)?at {M} (?:from .{{0,30}}? )?on {DATE}{TIME}", D, "expense", "ATM"),
    _p("transfer_out", AMT + rf" {BE} debited from (?:your )?{ACN} {ACC} (?:on {DATE} )?(?:and credited )?to (?:the )?{ACN} (?P<m>[^.]{{1,40}}?)(?: via| \(IMPS| \(NEFT| on |\.)", D, "expense", "Bank transfer"),
    _p("yes_acct", rf"An amount of {AMT} has been (?P<dc>debited|credited) (?:from|to) your {ACN} (?:number |no\.? )?{ACC} on {DATE}{TIME} on account of {M}(?: Available| For any|\. |$)", D, "expense", "Bank"),
    # ---- card bills: moving your own money, not spending
    _p("bill_received", rf"(?:payment of|received credits? of) {AMT} (?:has been received |is received )?(?:for|on|towards|to) your .{{0,30}}?Card(?: Account)? ?{ACC}(?:.{{0,60}}? on {DATE})?", C, "bill", "Card bill"),
    _p("bill_paid", rf"credit card bill was paid successfully.*?Bill amount ?: ?{AMT}(?:.*?Paid on ?: ?{DATE})?", D, "bill", "Card bill"),
    # ---- refunds
    _p("refund_merchant", rf"(?:refund|reversal) of {AMT} (?:has been |is )?(?:initiated|credited|processed) (?:to|on) your .{{0,30}}?Card {ACC} From Merchant: ?{M} Date Time: ?{DATE}{TIME}", C, "refund", "Credit card"),
    _p("refund_a", rf"(?:refund|reversal) of {AMT} (?:from {M} )?(?:has been |is )?credited to (?:your )?.{{0,30}}?(?:Card|A/c|Account) {ACC}(?: from (?P<n1>.{{1,50}}?))? on {DATE}(?:\. Info: ?(?P<n2>[^.]+))?", C, "refund", "Card"),
    _p("refund_b", AMT + rf" has been credited to your .{{0,30}}?Card {ACC} towards refund from {M} on {DATE}", C, "refund", "Credit card"),
    _p("refund_kotak", rf"amount of {AMT} has been credited to your .{{0,20}}?Account {ACC} against your recent (?P<m>Debit Card transaction)", C, "refund", "Debit card"),
    _p("refund_upi", AMT + rf" is credited to your .{{0,20}}?Account {ACC} for (?P<m>reversal of UPI transaction)", C, "refund", "UPI"),
    # ---- money in
    _p("credit_sender", AMT + rf" {BE} (?:successfully )?credited to your .{{0,20}}?{ACN} {ACC}\.? ?Transaction Details:? (?:a\. )?Date: ?{DATE} (?:b\. )?Sender: ?{M}(?: \(VPA: ?(?P<vpa>[^)]+)\)| c\.)", C, "income", "UPI"),
    _p("upi_credit", AMT + rf" {BE} (?:successfully )?credited to your (?:.{{0,12}}?){ACN} ?{ACC} by VPA (?P<vpa>\S+)(?: (?P<n1>.{{1,70}}?))? on {DATE}", C, "income", "UPI"),
    _p("upi_credit_sms", AMT + rf" credited to .{{0,14}}?{ACN} ?{ACC} on {DATE} by a/c linked to VPA (?P<vpa>\S+)", C, "income", "UPI"),
    _p("transfer_in", AMT + rf" {BE} credited to your {ACN} {ACC} on {DATE} and debited from the {ACN} {M} via", C, "income", "Bank transfer"),
    _p("credit_info", rf"(?:Account|Acct) {ACC} (?:has been |is )credited with {AMT} on {DATE}{TIME}\.? Info: ?{M}(?:\. |$)", C, "income", "Bank transfer"),
    _p("credit_from", rf"(?:Account|Acct) {ACC} (?:has been |is )credited (?:with|for|by) {AMT} on {DATE}(?: (?:by|via) (?P<rail>\w+))? from {M}(?:\. |$)", C, "income", "UPI"),
    _p("axis_credit", AMT + rf" has been credited to A/c no\. {ACC} on {DATE}(?: at)?{TIME}(?: IST)?\.?(?: Reference no\. ?-? ?{M}(?: |$))?", C, "income", "Bank transfer"),
    _p("kotak_neft_in", AMT + rf" has been credited to your .{{0,20}}?a/c {ACC} on {DATE} via (?P<rail>\w+) transaction from {M}(?:\. |$)", C, "income", "Bank transfer"),
    _p("kotak_imps_in", rf"account {ACC} is credited by {AMT} on {DATE} for (?P<m>IMPS transaction)", C, "income", "Bank transfer"),
    _p("kotak_upi_in", rf"received a UPI Credit in your .{{0,10}}?A/c \({ACC}.{{0,80}}?Date ?: ?{DATE}.{{0,40}}?Amount ?: ?{AMT}.{{0,40}}?Sender ?: ?{M} UPI", C, "income", "UPI"),
]

REF = re.compile(r"(?:UPI transaction reference (?:no|number)\.?|UPI Ref(?:erence)?(?: No| Number)?\.?(?: \(RRN\))?|Bank reference Number"
                 r"|\bRRN|IMPS Ref(?:erence)? No\.?|\bRef(?: No)?\.?|\bUPI:)\s*(?:is|:|-)?\s*:?\s*([0-9]{9,16})", re.I)
OTP = re.compile(r"\b\d{4,8} is (?:the |your )?(?:otp|one.?time)|(?:\botp\b|one.?time password)[^.]{0,160}? is:? \d{4,8}\b", re.I)
FAILED = re.compile(r"(?:has been|have been|was|is|got) (?:declined|unsuccessful|rejected)|could not be (?:processed|completed)"
                    r"|unsuccessful|(?:transaction|payment|txn)(?: has| was)? failed", re.I)
FUTURE = re.compile(r"will be (?:auto.?)?debited|has requested money|scheduled to be debited|is due (?:on|for)"
                    r"|upcoming (?:auto|mandate|e-mandate|payment)", re.I)
PROMO = re.compile(r"pre-?approved|total amount due|minimum amount due|statement (?:is|for|has)|e-?statement|apply now|exclusive offer"
                   r"|reward points on|loan account no|mandate has been|limited period|loan of|eligible for", re.I)
MOVED = re.compile(r"\b(?:debited|spent|paid|credited|withdrawn|purchase|transferred|deducted|used for)\b", re.I)
ANYAMT = re.compile(r"(?:Rs\.?|INR|₹)\s*([\d,]*\.?\d+)", re.I)
_MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def parse_when(ds, ts, fallback):
    base = None
    if ds:
        ds = ds.strip()
        try:
            m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", ds)
            if m:
                base = datetime(int(m[1]), int(m[2]), int(m[3]))
            m = None if base else re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$", ds)
            if m:
                y = int(m[3])
                base = datetime(y + 2000 if y < 100 else y, int(m[2]), int(m[1]))
            m = None if base else re.match(r"(\d{1,2})[-/ ]?([A-Za-z]{3})[A-Za-z]*[-/, ]*(\d{2,4})$", ds)
            if m and m[2].lower() in _MON:
                y = int(m[3])
                base = datetime(y + 2000 if y < 100 else y, _MON[m[2].lower()], int(m[1]))
            m = None if base else re.match(r"([A-Za-z]{3})[A-Za-z]* (\d{1,2}), ?(\d{4})$", ds)
            if m and m[1].lower() in _MON:
                base = datetime(int(m[3]), _MON[m[1].lower()], int(m[2]))
        except ValueError:
            base = None
    # A date far from the day the mail arrived was misread, so trust the mail.
    if base is None or abs((base.date() - fallback.date()).days) > 45:
        return fallback.replace(microsecond=0), False
    if ts:
        m = re.match(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap])?", ts, re.I)
        h, mi, s = int(m[1]), int(m[2]), int(m[3] or 0)
        if m[4]:
            h = h % 12 + (12 if m[4].lower() == "p" else 0)
        if h < 24 and mi < 60 and s < 60:
            return base.replace(hour=h, minute=mi, second=s), True
    if base.date() == fallback.date():
        return fallback.replace(microsecond=0), False
    return base.replace(hour=12), False


# (words to look for, clean name, category, kind)
KNOWN = [
    (r"instamart", "Instamart", "Groceries", None), (r"swiggy", "Swiggy", "Food delivery", None),
    (r"zomato|eternal lim", "Zomato", "Food delivery", None), (r"blinkit|grofers", "Blinkit", "Groceries", None),
    (r"zepto", "Zepto", "Groceries", None), (r"big ?basket|bbnow|innovative retail", "BigBasket", "Groceries", None),
    (r"\bd-?mart|avenue superm", "DMart", "Groceries", None), (r"country delight", "Country Delight", "Groceries", None),
    (r"milkbasket", "Milkbasket", "Groceries", None), (r"reliance (?:fresh|smart|retail)|jiomart", "Reliance / JioMart", "Groceries", None),
    (r"more retail", "More", "Groceries", None),
    (r"flipkar", "Flipkart", "Shopping", None), (r"amazon|amzn", "Amazon", "Shopping", None),
    (r"myntra", "Myntra", "Shopping", None), (r"\bajio", "Ajio", "Shopping", None), (r"nykaa", "Nykaa", "Shopping", None),
    (r"meesho", "Meesho", "Shopping", None), (r"decathlon", "Decathlon", "Shopping", None), (r"\bikea", "IKEA", "Home things", None),
    (r"tata ?cliq", "Tata CLiQ", "Shopping", None), (r"westside|zudio", "Westside / Zudio", "Shopping", None),
    (r"\bcroma", "Croma", "Shopping", None), (r"\buber", "Uber", "Cabs and local travel", None),
    (r"\bola\b|olacabs|ani tech", "Ola", "Cabs and local travel", None), (r"rapido|roppen", "Rapido", "Cabs and local travel", None),
    (r"namma ?yatri", "Namma Yatri", "Cabs and local travel", None), (r"\bbmrc|metro rail|namma metro", "Metro", "Cabs and local travel", None),
    (r"\birctc", "IRCTC", "Trips", None), (r"\bindigo\b|interglobe", "IndiGo", "Trips", None), (r"air india", "Air India", "Trips", None),
    (r"make ?my ?trip", "MakeMyTrip", "Trips", None), (r"goibibo", "Goibibo", "Trips", None), (r"cleartrip", "Cleartrip", "Trips", None),
    (r"red ?bus\b", "redBus", "Trips", None), (r"airbnb", "Airbnb", "Trips", None),
    (r"netflix", "Netflix", "Subscriptions", None), (r"spotify", "Spotify", "Subscriptions", None),
    (r"hotstar", "JioHotstar", "Subscriptions", None), (r"youtube", "YouTube", "Subscriptions", None),
    (r"google (?:play|one|cloud|storage|india)", "Google", "Subscriptions", None), (r"apple (?:serv|media|india|com)|itunes", "Apple", "Subscriptions", None),
    (r"anthropic|claude", "Claude", "Subscriptions", None), (r"openai|chatgpt", "OpenAI", "Subscriptions", None),
    (r"book ?my ?show|bigtree", "BookMyShow", "Fun", None), (r"\bpvr\b|\binox\b|cinepolis", "Cinema", "Fun", None), (r"\bsteam(?:games| )", "Steam", "Fun", None),
    (r"airtel", "Airtel", "Phone and internet", None), (r"\bjio\b|reliance jio", "Jio", "Phone and internet", None),
    (r"act fiber|atria conv", "ACT Fibernet", "Phone and internet", None), (r"vodafone", "Vi", "Phone and internet", None),
    (r"bescom|electricity|tata power", "Electricity", "Electricity", None),
    (r"nobroker", "NoBroker", "Rent", None), (r"mygate|apnacomplex", "Society", "Maintenance", None),
    (r"\bindane|hp gas|bharat ?gas|gail gas", "Gas", "Gas and water", None),
    (r"urban ?(?:company|clap)", "Urban Company", "House help", None), (r"snabbit", "Snabbit", "House help", None),
    (r"apollo", "Apollo", "Health", None), (r"\b1mg", "Tata 1mg", "Health", None), (r"pharmeasy", "PharmEasy", "Health", None),
    (r"netmeds", "Netmeds", "Health", None), (r"medplus", "MedPlus", "Health", None), (r"practo", "Practo", "Health", None),
    (r"thyrocare", "Thyrocare", "Health", None), (r"cult ?fit|curefit", "Cult", "Fitness", None),
    (r"starbucks", "Starbucks", "Eating out", None), (r"domino", "Domino's", "Eating out", None), (r"mcdonald", "McDonald's", "Eating out", None),
    (r"burger king", "Burger King", "Eating out", None), (r"third wave|blue tokai|chaayos", "Cafe", "Eating out", None),
    (r"indian ?oil|\biocl|bharat petro|\bbpcl|hindustan petro|\bhpcl|\bshell ", "Fuel", "Fuel", None), (r"fastag", "FASTag", "Cabs and local travel", None),
    (r"ferns ?n|\bfnp\b|\bigp\b", "Gift shop", "Gifts", None),
    (r"cred\.club|^cred\b|dreamplug", "CRED (card bill)", None, "bill"), (r"credit card (?:bill|payment)|\bccpay|cc payment", "Card bill", None, "bill"),
    (r"groww|nextbillion", "Groww", None, "investment"), (r"zerodha", "Zerodha", None, "investment"),
    (r"mutual fund|\.mf@|\bppfas|nippon india|indian clearing|\biccl\b", "Mutual fund", None, "investment"),
    (r"liquide", "Liquide", None, "investment"),
    (r"annual fee|late fee|service charge|\bgst\b", None, "Fees and charges", None),
]
_KNOWN = [(re.compile(a, re.I), b, c, k) for a, b, c, k in KNOWN]
_GATE = re.compile(r"^(?:PYU|PAYU|RAZ|RAZP|RZP|PAY|CCA|CF|BD|VIN|PTM|PHONEPE|EPC|IND|UPI)[*\-](?=\S)", re.I)


def tidy_merchant(raw, vpa=None):
    raw = (raw or "").strip(" .,;:-/*")
    m = re.match(r"^(\S+@\S+)(?: (.+))?$", raw)            # "id@bank NAME"
    if m and not vpa:
        vpa, raw = m[1], (m[2] or "")
    m = re.match(r"^(.+?) (\S+@\S+)$", raw)
    if m and not vpa:
        raw, vpa = m[1], m[2]
    raw = _GATE.sub("", raw)
    hay = " ".join(x for x in (raw, vpa) if x)
    for rx, name, cat, kind in _KNOWN:
        if rx.search(hay):
            return name or raw.title(), cat, kind, True
    if not raw and vpa:
        h = vpa.split("@")[0]
        if re.match(r"(?:paytmqr|paytm-|paytm\.|bharatpe|q\d|gpay-|vyapar)", h, re.I):
            return "Shop QR " + h[-4:], None, None, False
        raw = h if re.fullmatch(r"[\d-]+", h) else re.sub(r"[._-]+", " ", re.sub(r"\d+$", "", h) or h)
    if re.fullmatch(r"(?:ending )?[*xX ]*\d{3,}", raw):
        return "Account ending " + re.sub(r"\D", "", raw)[-4:], None, None, False
    raw = re.sub(r"\s+", " ", raw).strip()
    return (raw.title() if raw.isupper() or raw.islower() else raw) or "Unknown", None, None, False


def merchant_key(name):
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _axis_info(info):
    """UPI/P2M/6324../ZEPTO -> (name, ref, method)"""
    parts = [p.strip() for p in info.split("/")]
    head = parts[0].upper()
    ref = next((p for p in parts if re.fullmatch(r"\d{9,16}", p)), None)
    if head in ("UPI", "IMPS") and len(parts) >= 4:
        return parts[3] or "Transfer", ref, head
    if head in ("NEFT", "RTGS"):
        return "Bank transfer", ref, "Bank transfer"
    if head.startswith("ECOM") or head.startswith("POS"):
        return (parts[1] if len(parts) > 1 else info), ref, "Debit card"
    if "_EMI" in info.upper():
        return "Loan EMI", ref, "Auto-debit"
    if len(parts) >= 3:
        return parts[-1] or parts[1], ref, "Net banking"
    return info, ref, "Bank"


def _paise(s):
    try:
        return int(round(float(s.replace(",", "")) * 100))
    except ValueError:
        return 0


def read_alert(bank, subject, body, received):
    """-> ("txn", dict) | ("look", dict) | ("skip", reason)"""
    text = to_text(body)[:20000]
    subject = to_text(subject)
    whole = subject + ". " + text
    if OTP.search(whole):
        return "skip", "otp"
    for name, rx, direction, kind, method in PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        g = m.groupdict()
        near = text[max(0, m.start() - 200): m.end() + 60]
        if FAILED.search(subject) or FAILED.search(near):
            return "skip", "failed"
        if FUTURE.search(m.group(0)):
            return "skip", "future"
        paise = _paise(g["amt"])
        if paise <= 0:
            return "skip", "zero"
        if g.get("dc"):
            direction = D if g["dc"].lower().startswith("deb") else C
            kind = "expense" if direction == D else "income"
        ref = None
        raw, vpa = g.get("n1") or g.get("n2") or g.get("m") or "", (g.get("vpa") or "").strip(" .") or None
        if name.startswith("axis_"):
            raw, ref, method = _axis_info(raw)
        if g.get("ct"):
            method = g["ct"].strip().capitalize() + " card"
        if g.get("viaupi"):
            method = "Card UPI"
        rail = (g.get("rail") or "").strip().upper()
        if rail == "UPI":
            method = "UPI"
        elif rail in ("NEFT", "IMPS", "RTGS"):
            method = "Bank transfer"
        if kind == "bill":
            merchant, cat, k2, known = bank + " card bill", None, None, True
        elif method == "ATM":
            merchant, cat, k2, known = "ATM cash", "Cash", None, True
        else:
            merchant, cat, k2, known = tidy_merchant(raw, vpa)
        if k2 and kind == "expense":
            kind = k2
        if not ref:
            r = REF.search(text)
            ref = r.group(1) if r else None
        when, exact = parse_when(g.get("date"), g.get("time"), received)
        out = dict(bank=bank, amount=paise, direction=direction, kind=kind, method=method, merchant=merchant,
                   raw=(raw + (" " + vpa if vpa and vpa not in raw else "")).strip()[:140], category=cat, known=known,
                   acct=re.sub(r"\D", "", g.get("acct") or "")[-4:], ref=ref,
                   ts=when.isoformat(timespec="seconds"), exact=exact, pattern=name)
        cur = g["cur"].upper().rstrip(".")
        if cur not in ("RS", "INR", "₹"):
            out["foreign"] = "%s %s" % (cur, g["amt"])
            return "look", out
        return "txn", out
    if FAILED.search(whole) or FUTURE.search(whole):
        return "skip", "not a completed payment"
    if PROMO.search(whole):
        return "skip", "promo or statement"
    a = ANYAMT.search(whole)
    if a and MOVED.search(whole):
        came_in = re.search(r"credited|received", whole, re.I) and not re.search(r"debited|spent|paid", whole, re.I)
        return "look", dict(bank=bank, amount=_paise(a.group(1)), ts=received.isoformat(timespec="seconds"),
                            merchant="", method="", acct="", direction=C if came_in else D)
    return "skip", "no payment in it"


def mask(text):
    """Hide long numbers and addresses before anything is stored or shown."""
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\b", "[id]", text)
    return re.sub(r"\d{5,}", lambda m: "x" * (len(m[0]) - 4) + m[0][-4:], text)


APP_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#8f1d33">
<title>Kharcha</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%238f1d33'/%3E%3Cpath d='M7 4v24' stroke='%23f2b632' stroke-width='2' stroke-dasharray='3 2.4'/%3E%3Cpath d='M13 9h12M13 14h12M17 9c7 0 7 9 0 9h-4l9 7' stroke='%23fff' stroke-width='2.4' fill='none'/%3E%3C/svg%3E">
<style>
:root{--page:#eef1f6;--sheet:#fff;--ink:#1a2140;--soft:#59627d;--rule:#d8deea;--cloth:#8f1d33;--thread:#f2b632;--fill:#e7ebf3;--good:#14694a;--bar:#3c4f9f;--on:#fff;--flag:#fff4d6;--flagink:#6b4a00;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--page:#121626;--sheet:#1b2136;--ink:#e9ecf7;--soft:#a3acc8;--rule:#313a57;--cloth:#7d1a2e;--fill:#28304a;--good:#6fd0a5;--bar:#8698ea;--flag:#3a3115;--flagink:#f5d27a;color-scheme:dark}}
*{box-sizing:border-box;margin:0}
body{background:var(--page);color:var(--ink);font:16px/1.45 "Avenir Next",Avenir,"Segoe UI",Roboto,system-ui,sans-serif;-webkit-text-size-adjust:100%}
button,input,select,textarea{font:inherit;color:inherit}
button{cursor:pointer;border:0;background:none}
:focus-visible{outline:3px solid var(--thread);outline-offset:2px}
.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.soft{color:var(--soft)}.small{font-size:14px}
header{background:var(--cloth);color:#fff;position:sticky;top:0;z-index:5;padding:env(safe-area-inset-top) 0 0}
header:after{content:"";display:block;border-bottom:2px dashed var(--thread);margin-top:0;transform:translateY(-6px)}
.top{max-width:1040px;margin:auto;display:flex;align-items:center;gap:12px;padding:12px 16px 16px}
.top h1{font-size:22px;font-weight:700;letter-spacing:-.01em;flex:1}
.top button{color:#fff;padding:8px 12px;border-radius:8px;background:#ffffff24;min-height:40px}
nav{position:fixed;bottom:0;left:0;right:0;background:var(--sheet);border-top:1px solid var(--rule);display:flex;z-index:6;padding-bottom:env(safe-area-inset-bottom)}
nav button{flex:1;padding:10px 2px 11px;color:var(--soft);font-size:14px;font-weight:600;border-top:3px solid transparent;min-height:52px}
nav button[aria-current=page]{color:var(--ink);border-top-color:var(--cloth)}
nav b{background:var(--thread);color:#33260a;border-radius:9px;padding:0 6px;font-size:12px;margin-left:4px}
main{max-width:1040px;margin:auto;padding:18px 16px 110px}
h2{font-size:20px;font-weight:700;letter-spacing:-.01em}
h3{font-size:16px;font-weight:700;margin:26px 0 8px}
.bar1{display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap}.bar1 h2{flex:1}
.btn{background:var(--ink);color:var(--page);border-radius:8px;padding:9px 16px;font-weight:600;min-height:42px}
.btn.quiet{background:var(--fill);color:var(--ink)}.btn.danger{background:none;color:#c22a3f;padding-inline:8px}
@media (prefers-color-scheme:dark){.btn.danger{color:#ff8f9d}}
.btn:disabled{opacity:.5}
.ledger{background:var(--sheet);border-top:2px solid var(--ink)}
.day{padding:12px 14px 4px;font-size:14px;font-weight:600;color:var(--soft)}
.row{display:grid;grid-template-columns:1fr auto;gap:2px 12px;width:100%;text-align:left;padding:11px 14px;border-bottom:1px solid var(--rule);align-items:baseline}
button.row:hover{background:var(--fill)}
.row .n{font-weight:600;overflow-wrap:anywhere}.row .a{font-weight:600;text-align:right}
.row .d,.row .s{font-size:14px;color:var(--soft)}.row .s{text-align:right}
.pair{display:flex;border-bottom:1px solid var(--rule);align-items:center}.pair .row{border:0;flex:1;min-width:0}
.pair .ok{margin-right:12px;background:var(--fill);border-radius:8px;padding:8px 12px;font-weight:600;font-size:14px;min-height:40px;white-space:nowrap}
.in{color:var(--good)}
.note{background:var(--flag);color:var(--flagink);padding:12px 14px;border-radius:8px;margin-bottom:14px}
.note button{font-weight:700;text-decoration:underline;text-underline-offset:3px;padding:4px 0}
.empty{background:var(--sheet);padding:34px 20px;border-top:2px solid var(--ink)}.empty p{max-width:56ch;margin:6px 0 16px;color:var(--soft)}
.total{font-size:42px;font-weight:700;letter-spacing:-.03em;line-height:1.1}
.sum{display:grid;gap:18px 40px;grid-template-columns:1fr;margin-bottom:8px}
.facts{display:grid;grid-template-columns:1fr auto;gap:5px 20px;max-width:420px;align-content:end}.facts dd{text-align:right;font-weight:600}
.bars{display:grid;gap:3px}
.b{display:grid;grid-template-columns:minmax(108px,34%) 1fr auto;gap:10px;align-items:center;width:100%;text-align:left;padding:6px 0;min-height:36px}
.b span:first-child{overflow-wrap:anywhere;line-height:1.25}
.b i{display:block;height:12px;background:var(--bar);border-radius:0 4px 4px 0;min-width:2px}
.b:hover i{opacity:.75}
.cols{display:grid;gap:0 48px}
@media(min-width:800px){.cols,.sum{grid-template-columns:1fr 1fr}
 nav{position:sticky;top:0;bottom:auto;border:0;border-bottom:1px solid var(--rule);justify-content:center;padding:0}nav button{flex:0 1 150px;border-top:0;border-bottom:3px solid transparent}nav button[aria-current=page]{border-bottom-color:var(--cloth)}
 header{position:static}main{padding-bottom:60px}}
dialog{border:0;padding:0;background:var(--sheet);color:var(--ink);width:100%;max-width:560px;max-height:94dvh;margin:auto auto 0;border-radius:16px 16px 0 0;overflow:auto}
@media(min-width:620px){dialog{margin:auto;border-radius:12px}}
dialog::backdrop{background:#0a0d1a99}
.sheet{padding:18px 18px calc(18px + env(safe-area-inset-bottom))}
.sheet .head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;margin-bottom:4px}
.f{margin-top:16px;border:0;padding:0}.f>label,.f>legend{display:block;font-size:14px;font-weight:600;color:var(--soft);margin-bottom:6px;padding:0}
input:not([type=checkbox]),select,textarea{width:100%;background:var(--page);border:1px solid var(--rule);border-radius:8px;padding:10px 12px;min-height:44px}
textarea{min-height:90px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.chips{display:flex;flex-wrap:wrap;gap:7px}
.chips button{background:var(--fill);border-radius:8px;padding:8px 12px;min-height:40px}
.chips button[aria-pressed=true]{background:var(--ink);color:var(--page);font-weight:600}
.split{display:grid;grid-template-columns:1fr 78px 112px;gap:8px;align-items:center;margin-bottom:7px}
.check{display:flex;gap:10px;align-items:center;margin-top:16px;min-height:40px}.check input{width:20px;height:20px;flex:none}
.foot{display:flex;gap:10px;margin-top:20px;align-items:center;position:sticky;bottom:0;background:var(--sheet);padding:10px 0 4px}.foot .btn:last-child{margin-left:auto}
.set{background:var(--sheet);padding:16px;border-top:2px solid var(--ink)}
.set p{max-width:66ch}.set p+*{margin-top:10px}
.line{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:9px 0;border-bottom:1px solid var(--rule);flex-wrap:wrap}.line>span{min-width:0;overflow-wrap:anywhere}
.inline{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.inline input,.inline select{flex:1 1 150px;width:auto}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:6px 8px 6px 0;font-weight:400}th{color:var(--soft);font-size:14px;font-weight:600}td input{max-width:92px}
.err{color:#c22a3f;font-weight:600;margin-top:12px}@media (prefers-color-scheme:dark){.err{color:#ff8f9d}}
#toast{position:fixed;left:50%;bottom:84px;transform:translateX(-50%);background:var(--ink);color:var(--page);padding:11px 18px;border-radius:8px;z-index:20;max-width:92vw}#toast:empty{display:none}
ol{padding-left:22px}li{margin:5px 0}code{background:var(--fill);padding:1px 6px;border-radius:4px;overflow-wrap:anywhere}
pre{white-space:pre-wrap;background:var(--page);padding:12px;border-radius:8px;font:14px/1.45 inherit;overflow-wrap:anywhere}
a{color:inherit}
</style>
</head>
<body>
<header><div class="top"><h1>Kharcha</h1><button id="sync">Sync</button><button id="add">Add</button></div></header>
<nav id="nav" aria-label="Sections"></nav>
<main id="main"></main>
<dialog id="dlg"><div class="sheet" id="sheet"></div></dialog>
<div id="toast" role="status"></div>
<script>
"use strict";
const $=s=>document.querySelector(s), main=$("#main"), dlg=$("#dlg"), sheet=$("#sheet");
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const rs=(p,dec)=>{const v=Math.abs(p)/100;return (p<0?"−":"")+"₹"+v.toLocaleString("en-IN",{minimumFractionDigits:dec&&v%1?2:0,maximumFractionDigits:dec&&v%1?2:0})};
const paise=v=>Math.round(parseFloat(String(v).replace(/[,₹\s]/g,""))*100)||0;
let S=null, tab="tag", month=null, filt={}, list=[];
async function api(path,body){
  const r=await fetch("/api/"+path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Kharcha":"1"},body:JSON.stringify(body)});
  const j=await r.json().catch(()=>({error:"The app on your Mac did not answer properly."}));
  if(r.status===401){askPin();throw new Error("")}
  if(!r.ok)throw new Error(j.error||"Something went wrong.");
  return j;
}
let tt;function toast(m){if(!m)return;$("#toast").textContent=m;clearTimeout(tt);tt=setTimeout(()=>$("#toast").textContent="",4200)}
const guard=fn=>async(...a)=>{try{return await fn(...a)}catch(e){const b=dlg.open&&$("#err");if(b)b.textContent=e.message;else toast(e.message==="Failed to fetch"||e.message==="Load failed"?"Cannot reach Kharcha. Is your Mac awake and on the same Wi-Fi?":e.message)}};
const monthName=m=>new Date(m+"-15").toLocaleDateString("en-IN",{month:"long",year:"numeric"});
const shift=(m,n)=>{let[y,k]=m.split("-").map(Number);k+=n;if(k<1){k=12;y--}if(k>12){k=1;y++}return y+"-"+String(k).padStart(2,"0")};
const dayName=d=>new Date(d+"T12:00").toLocaleDateString("en-IN",{weekday:"short",day:"numeric",month:"short"});
const cardName=t=>{const k=((t.bank||"")+" "+(t.acct||"")).trim();const c=S.cards.find(c=>c.key===k);return (c&&c.name)||k||t.method||"Cash"};
const kindName={expense:"Spending",income:"Money in",refund:"Refund",bill:"Card bill or own transfer",investment:"Investment",settlement:"Settling up"};

function describe(t){
  if(t.kind==="settlement")return t.direction==="credit"?t.person+" paid you back":"You paid "+t.person+" back";
  if(t.kind!=="expense"&&t.kind!=="refund")return kindName[t.kind];
  const a=[t.category||"No category"];if(t.purpose&&t.purpose!=="Me")a.push("for "+t.purpose.toLowerCase());
  return (t.kind==="refund"?"Refund, ":"")+a.join(", ");
}
function row(t){
  const plus=t.direction==="credit", split=t.mine!==t.amount;
  return `<button class="row" data-id="${t.id}"><span class="n">${esc(t.merchant)}</span><span class="a num ${plus?"in":""}">${plus?"+":""}${rs(t.amount,1)}</span>
  <span class="d">${esc(describe(t))}${t.note?" ("+esc(t.note)+")":""}</span><span class="s">${t.person&&t.kind!=="settlement"?esc(t.person)+" paid":split?"your share "+rs(t.mine,1):esc(cardName(t))}</span></button>`;
}
function ledger(tx,ok){
  let d="",h="";
  for(const t of tx){const k=t.ts.slice(0,10);if(k!==d){d=k;h+=`<div class="day">${dayName(k)}</div>`}
    const can=ok&&(t.category||!["expense","refund"].includes(t.kind));
    h+=ok?`<div class="pair">${row(t)}${can?`<button class="ok" data-ok="${t.id}" aria-label="${esc(t.merchant)} looks right">Looks right</button>`:""}</div>`:row(t)}
  return `<div class="ledger">${h}</div>`;
}
function drawNav(){
  const n=S.to_tag+S.to_look;
  $("#nav").innerHTML=[["tag","To tag",n],["month","Month"],["all","All"],["split","Split"],["set","Settings"]].map(([k,l,c])=>
   `<button data-tab="${k}" ${tab===k?'aria-current="page"':""}>${l}${c?`<b>${c}</b>`:""}</button>`).join("");
}
const load=guard(async()=>{S=await api("state");month=month||S.today.slice(0,7);drawNav();await draw();$("#sync").textContent=S.sync.running?"Syncing":"Sync";if(S.sync.running)setTimeout(poll,1500)});
const poll=guard(async()=>{const was=S.to_tag+S.to_look,txt=S.sync.text;S=await api("state");$("#sync").textContent=S.sync.running?"Syncing":"Sync";drawNav();
  if(S.sync.running){if(S.sync.text&&S.sync.text!==txt)toast(S.sync.text);setTimeout(poll,1500)}else{const e=S.accounts.find(a=>a.last_error);toast(e?e.last_error:S.to_tag+S.to_look>was?`${S.to_tag+S.to_look-was} new to check`:"Up to date")}
  if(!dlg.open&&!(document.activeElement&&document.activeElement.matches("main input,main select")))await draw()});
async function draw(){await ({tag:drawTag,month:drawMonth,all:drawAll,split:drawSplit,set:drawSet})[tab]()}

async function drawTag(){
  const [tx,look]=await Promise.all([api("txns?status=new&limit=300"),api("look")]);list=tx;
  let h="";
  const bad=S.accounts.filter(a=>a.last_error);
  if(bad.length)h+=`<div class="note">${esc(bad[0].email)}: ${esc(bad[0].last_error)}</div>`;
  if(S.demo)h+=`<div class="note">Demo with invented payments. Nothing here is saved.</div>`;
  if(!S.accounts.length&&!tx.length&&!look.length){
    main.innerHTML=h+`<div class="empty"><h2>Connect your Gmail to begin</h2><p>Kharcha finds the payment alerts your banks and cards send, and lists each one here for you to tag. The mail is read on this Mac and nothing is sent anywhere.</p><button class="btn" data-tab="set">Add Gmail</button></div>`;return}
  if(look.length)h+=`<div class="note">${look.length} bank mail${look.length>1?"s":""} could not be read fully. <button id="looks">Check ${look.length>1?"them":"it"}</button></div>`;
  const sure=tx.filter(t=>t.known&&(t.category||!["expense","refund"].includes(t.kind)));
  if(!tx.length)h+=`<div class="empty"><h2>All tagged</h2><p>New payments show up here after each sync, which runs every 15 minutes while your Mac is awake.</p><button class="btn" data-tab="month">See this month</button></div>`;
  else h+=`<div class="bar1"><h2>${S.to_tag} to tag</h2>${sure.length>1?`<button class="btn quiet" id="allok">Accept ${sure.length} known shops</button>`:""}</div>`+ledger(tx,true);
  main.innerHTML=h;
  if($("#looks"))$("#looks").onclick=()=>openLook(look);
  if($("#allok"))$("#allok").onclick=guard(async()=>{const r=await api("accept",{ids:sure.map(t=>t.id)});toast(r.n+" accepted");load()});
}
const bars=(o,key)=>{const e=Object.entries(o).filter(x=>x[1]>0).sort((a,b)=>b[1]-a[1]);const mx=Math.max(1,...e.map(x=>x[1]));
  return `<div class="bars">${e.map(([k,v])=>`<button class="b" data-f="${key}" data-v="${esc(k)}" title="${esc(k)}: ${rs(v,1)}"><span>${esc(key==="card"?((S.cards.find(c=>c.key===k)||{}).name||k):k)}</span><i style="width:${v/mx*100}%"></i><span class="num">${rs(v)}</span></button>`).join("")||'<p class="soft">Nothing yet.</p>'}</div>`};
const monthBar=`<button class="btn quiet" data-m="-1" aria-label="Earlier month">‹</button><button class="btn quiet" data-m="1" aria-label="Later month">›</button>`;
async function drawMonth(){
  const s=await api("summary?month="+month), diff=s.mine-s.prev_mine;
  main.innerHTML=`<div class="bar1"><h2>${monthName(month)}</h2>${monthBar}</div>
  <div class="sum"><div><p class="soft">Your own spending</p><p class="total num">${rs(s.mine)}</p>
  <p class="soft small">${s.prev_mine?`${rs(Math.abs(diff))} ${diff>0?"more":"less"} than all of ${monthName(shift(month,-1))}`:""}</p></div>
  <dl class="facts num"><dt>Left your accounts</dt><dd>${rs(s.paid)}</dd><dt>Others' share of that</dt><dd>${rs(s.others)}</dd><dt>Invested</dt><dd>${rs(s.invested)}</dd><dt>Money in</dt><dd>${rs(s.income)}</dd></dl></div>
  ${s.untagged?`<div class="note">${s.untagged} payment${s.untagged>1?"s":""} this month still need${s.untagged>1?"":"s"} a check, so this may shift. <button data-tab="tag">Tag now</button></div>`:""}
  <div class="cols"><section><h3>Your share by category</h3>${bars(s.by_category,"category")}</section><section><h3>Who it was for</h3>${bars(s.by_purpose,"purpose")}<h3>Paid from</h3>${bars(s.by_card,"card")}</section></div>
  <h3>Take it out</h3><div class="inline"><a class="btn quiet" href="/api/export.csv?month=${month}">Spreadsheet (CSV)</a><a class="btn quiet" href="/api/moneymanager.tsv?month=${month}">Money Manager file</a></div>`;
}
async function drawAll(){
  const q=new URLSearchParams({month,...Object.fromEntries(Object.entries(filt).filter(x=>x[1]))});
  const tx=await api("txns?"+q);list=tx;
  const opt=(a,v,all)=>`<option value="">${all}</option>`+a.map(x=>`<option ${x===v?"selected":""}>${esc(x)}</option>`).join("");
  const focus=document.activeElement&&document.activeElement.id==="q";
  main.innerHTML=`<div class="bar1"><h2>${monthName(month)}</h2>${monthBar}</div>
  <div class="inline" style="margin:0 0 14px"><input id="q" type="search" placeholder="Search shop or note" aria-label="Search" value="${esc(filt.q||"")}"><select id="fc" aria-label="Category">${opt(S.categories,filt.category,"All categories")}</select><select id="fp" aria-label="For">${opt(S.purposes,filt.purpose,"For anyone")}</select>
  <select id="fk" aria-label="Card"><option value="">All cards and accounts</option>${S.cards.map(c=>`<option value="${esc(c.key)}" ${filt.card===c.key?"selected":""}>${esc(c.name||c.key)}</option>`).join("")}</select></div>
  ${tx.length?ledger(tx):`<div class="empty"><h2>No payments match</h2><p>Try another month or clear the filters.</p><button class="btn quiet" id="clr">Clear filters</button></div>`}`;
  const go=guard(drawAll);
  $("#q").oninput=e=>{filt.q=e.target.value;clearTimeout(go.t);go.t=setTimeout(go,250)};
  $("#fc").onchange=e=>{filt.category=e.target.value;go()};$("#fp").onchange=e=>{filt.purpose=e.target.value;go()};$("#fk").onchange=e=>{filt.card=e.target.value;go()};
  if($("#clr"))$("#clr").onclick=()=>{filt={};go()};
  if(focus){const i=$("#q");i.focus();i.setSelectionRange(i.value.length,i.value.length)}
}
let who=null;
async function drawSplit(){
  if(!S.people.length){main.innerHTML=`<div class="empty"><h2>Add your flatmate</h2><p>Once you add a flatmate, house expenses can be split with your usual shares, and this page shows who owes whom.</p><button class="btn" data-tab="set">Add a person</button></div>`;return}
  const b=await api("people");who=who&&who in b?who:S.people[0].name;
  const tx=await api("txns?limit=300&person="+encodeURIComponent(who));list=tx;
  const v=b[who]||0;
  main.innerHTML=`<div class="bar1"><h2>Split</h2></div>${S.people.length>1?`<div class="chips" style="margin-bottom:18px">${S.people.map(p=>`<button data-who="${esc(p.name)}" aria-pressed="${p.name===who}">${esc(p.name)} <span class="num">${rs(b[p.name]||0)}</span></button>`).join("")}</div>`:""}
  <p class="soft">${Math.abs(v)<100?`You and ${esc(who)} are settled`:v>0?`${esc(who)} owes you`:`You owe ${esc(who)}`}</p><p class="total num">${rs(Math.abs(v))}</p>
  <div class="inline" style="margin:14px 0 22px"><button class="btn" id="settle" ${Math.abs(v)<100?"disabled":""}>Settle up</button><button class="btn quiet" id="theypaid">${esc(who)} paid for something</button></div>
  ${tx.length?ledger(tx):`<p class="soft">No shared payments with ${esc(who)} yet.</p>`}`;
  $("#settle").onclick=()=>openTxn({kind:"settlement",direction:v>0?"credit":"debit",person:who,amount:Math.abs(v),merchant:who,method:"UPI"});
  $("#theypaid").onclick=()=>openTxn({kind:"expense",person:who,amount:0,merchant:"",purpose:"House",category:"Groceries",their:true});
}

/* ------- payment sheet ------- */
function openTxn(t,opts={}){
  const E={kind:"expense",direction:"debit",amount:0,merchant:"",category:null,purpose:null,note:"",person:null,...t};
  E.ts=(E.ts||S.today+"T"+new Date().toTimeString().slice(0,8));
  let sp={...(t.splits||{})}, touched=!!t.id&&t.status==="done";
  const isNew=!t.id;
  const spend=()=>E.kind==="expense"||E.kind==="refund";
  const house=()=>{const s=S.house_shares[E.category]||S.house_shares["*"]||{};const o={};for(const[p,v]of Object.entries(s))if(S.people.some(x=>x.name===p))o[p]=Math.round(E.amount*v/100);return o};
  const draw=()=>{
    const others=Object.values(sp).reduce((a,b)=>a+b,0), mine=E.amount-others;
    sheet.innerHTML=`<div class="head"><div style="min-width:0"><h2 style="overflow-wrap:anywhere">${isNew?(E.kind==="settlement"?"Settle up":"Add a payment"):esc(E.merchant)}</h2>${isNew?"":`<p class="soft small">${dayName(E.ts.slice(0,10))}, ${esc(cardName(E))}${E.method?", "+esc(E.method):""}</p>`}</div>${isNew?"":`<p class="num" style="font-size:24px;font-weight:700">${rs(E.amount,1)}</p>`}</div>
    ${!isNew&&E.raw&&E.raw.toLowerCase()!==E.merchant.toLowerCase()?`<p class="soft small" style="overflow-wrap:anywhere">In the alert: ${esc(E.raw)}</p>`:""}
    ${isNew?`<div class="two"><div class="f"><label for="amt">Amount in ₹</label><input id="amt" inputmode="decimal" value="${E.amount?E.amount/100:""}"></div><div class="f"><label for="when">Date</label><input id="when" type="date" value="${E.ts.slice(0,10)}"></div></div>
      ${E.kind!=="settlement"?`<div class="f"><label for="mer">Paid to</label><input id="mer" value="${esc(E.merchant)}" maxlength="80"></div>`:""}`:""}
    ${opts.paste?`<div class="f"><label for="pst">Or paste a bank SMS</label><textarea id="pst" placeholder="Paste the message and the details fill in"></textarea></div>`:""}
    ${E.kind==="settlement"?`<div class="f"><label for="sper">With</label><select id="sper">${S.people.map(p=>`<option ${p.name===E.person?"selected":""}>${esc(p.name)}</option>`).join("")}</select></div><div class="f"><label for="sdir">What happened</label><select id="sdir"><option value="credit" ${E.direction==="credit"?"selected":""}>They paid me back</option><option value="debit" ${E.direction==="debit"?"selected":""}>I paid them back</option></select></div>`:""}
    ${spend()?`<fieldset class="f"><legend>Who was it for?</legend><div class="chips">${S.purposes.map(p=>`<button data-p="${p}" aria-pressed="${E.purpose===p}">${p}</button>`).join("")}</div></fieldset>
      <fieldset class="f"><legend>Category</legend><div class="chips">${S.categories.map(c=>`<button data-c="${esc(c)}" aria-pressed="${E.category===c}">${esc(c)}</button>`).join("")}</div></fieldset>
      ${S.people.length?`<fieldset class="f"><legend>${E.person?"Shares":"Split with"}</legend>${S.people.map(p=>{const a=sp[p.name]||0;return `<div class="split"><span>${esc(p.name)}</span><input data-pc="${esc(p.name)}" inputmode="decimal" aria-label="${esc(p.name)} percent" placeholder="%" value="${a&&E.amount?+(a*100/E.amount).toFixed(1):""}"><input data-am="${esc(p.name)}" inputmode="decimal" aria-label="${esc(p.name)} rupees" placeholder="₹" value="${a?a/100:""}"></div>`}).join("")}
      <p id="mine" class="${mine<0?"err":"soft"} small">${mine<0?"Shares are more than the payment":"Your share: "+rs(mine,1)}</p>
      ${isNew||E.person?`<div class="f"><label for="payer">Paid by</label><select id="payer"><option value="">Me</option>${S.people.map(p=>`<option ${E.person===p.name?"selected":""}>${esc(p.name)}</option>`).join("")}</select></div>`:""}</fieldset>`:""}`:""}
    <div class="f"><label for="note">Note</label><input id="note" maxlength="300" value="${esc(E.note)}" placeholder="Optional, like Diwali gift for Maa"></div>
    ${E.kind!=="settlement"||!isNew?`<div class="f"><label for="kind">Type</label><select id="kind">${Object.entries(kindName).filter(([k])=>k!=="settlement"||S.people.length).map(([k,l])=>`<option value="${k}" ${k===E.kind?"selected":""}>${l}</option>`).join("")}</select></div>`:""}
    ${!isNew?`<div class="f"><label for="mer">Name</label><input id="mer" value="${esc(E.merchant)}" maxlength="80"></div>`:""}
    ${spend()&&E.source!=="manual"&&!isNew?`<label class="check"><input type="checkbox" id="always" ${E.always?"checked":""}><span>Always tag ${esc(E.merchant)} like this</span></label>`:""}
    <p class="err" id="err" role="alert"></p>
    <div class="foot">${!isNew?`<button class="btn danger" id="del">Delete</button>`:`<button class="btn quiet" id="x">Cancel</button>`}<button class="btn" id="save">${opts.next?"Save and next":"Save"}</button></div>`;
    wire();
  };
  const keep=()=>{const g=i=>$("#"+i);if(g("amt"))E.amount=paise(g("amt").value);if(g("when")&&g("when").value)E.ts=g("when").value+E.ts.slice(10);if(g("mer"))E.merchant=g("mer").value;E.note=g("note").value;if(g("always"))E.always=g("always").checked;if(g("payer"))E.person=g("payer").value||null};
  const again=()=>{keep();const y=dlg.scrollTop;draw();dlg.scrollTop=y};
  const showMine=()=>{const m=E.amount-Object.values(sp).reduce((a,b)=>a+b,0),el=$("#mine");if(!el)return;el.className=(m<0?"err":"soft")+" small";el.textContent=m<0?"Shares are more than the payment":"Your share: "+rs(m,1)};
  function wire(){
    sheet.querySelectorAll("[data-p]").forEach(b=>b.onclick=()=>{E.purpose=b.dataset.p;if(!touched)sp=E.purpose==="House"?house():{};if(E.purpose==="Gift"&&!E.category)E.category="Gifts";if(E.purpose==="Family"&&!E.category)E.category="Family support";again()});
    sheet.querySelectorAll("[data-c]").forEach(b=>b.onclick=()=>{E.category=b.dataset.c;if(!E.purpose&&S.house.includes(E.category))E.purpose="House";if(!touched&&E.purpose==="House")sp=house();again()});
    sheet.querySelectorAll("[data-pc]").forEach(i=>i.oninput=()=>{keep();touched=true;const v=Math.round(E.amount*(parseFloat(i.value)||0)/100);sp[i.dataset.pc]=v;sheet.querySelector(`[data-am="${CSS.escape(i.dataset.pc)}"]`).value=v?v/100:"";showMine()});
    sheet.querySelectorAll("[data-am]").forEach(i=>i.oninput=()=>{keep();touched=true;const v=paise(i.value);sp[i.dataset.am]=v;sheet.querySelector(`[data-pc="${CSS.escape(i.dataset.am)}"]`).value=v&&E.amount?+(v*100/E.amount).toFixed(1):"";showMine()});
    if($("#amt"))$("#amt").onchange=()=>{const old=E.amount;keep();if(spend()){if(!touched&&E.purpose==="House")sp=house();else if(old)for(const p in sp)sp[p]=Math.round(sp[p]*E.amount/old)}again()};
    if($("#kind"))$("#kind").onchange=e=>{keep();const k=e.target.value;E.kind=k;if(isNew)E.direction=k==="income"||k==="refund"?"credit":"debit";if(k==="settlement"&&!E.person)E.person=S.people[0].name;if(k!=="settlement"&&t.kind==="settlement")E.person=null;draw()};
    if($("#sper"))$("#sper").onchange=e=>{E.person=e.target.value;if(isNew)E.merchant=E.person};
    if($("#sdir"))$("#sdir").onchange=e=>E.direction=e.target.value;
    if($("#pst"))$("#pst").oninput=guard(async e=>{if(e.target.value.trim().length<20)return;const o=await api("paste",{text:e.target.value});if(o.foreign)o.amount=0;opts.paste=false;Object.assign(E,o);if(!E.purpose&&S.house.includes(E.category)){E.purpose="House";sp=house()}draw();toast(o.foreign?"Paid as "+o.foreign+". Enter the rupee amount.":"Filled from the message")});
    if($("#x"))$("#x").onclick=()=>dlg.close();
    if($("#del"))$("#del").onclick=e=>{if(e.target.dataset.sure){guard(async()=>{await api("txn/delete",{id:E.id});dlg.close();toast("Deleted");load()})()}else{e.target.dataset.sure=1;e.target.textContent="Delete for good?"}};
    $("#save").onclick=guard(async()=>{
      keep();
      if(spend()&&!E.category)throw new Error("Pick a category.");if(spend()&&!E.purpose)throw new Error("Pick who it was for.");
      const b={kind:E.kind,direction:E.direction,amount:E.amount,merchant:E.merchant,category:E.category,purpose:E.purpose,note:E.note,person:E.person,ts:E.ts,splits:spend()?sp:{},always:!!E.always};
      if(E.id)b.id=E.id;else Object.assign(b,{method:E.method,bank:E.bank,acct:E.acct,ref:E.ref});
      const r=await api("txn",b);
      if(opts.look)await api("look/done",{id:opts.look});
      toast(r.also?`Saved, and ${r.also} more from ${E.merchant}`:"Saved");
      if(opts.next){const at=list.findIndex(x=>x.id===E.id),fresh=await api("txns?status=new&limit=300");list=fresh;
        if(fresh.length){openTxn(fresh[Math.min(Math.max(at,0),fresh.length-1)],{next:true});dlg.scrollTop=0;S=await api("state");drawNav();await drawTag();return}}
      dlg.close();load()});
  }
  if(E.their&&!Object.keys(sp).length)sp=house();
  draw();if(!dlg.open)dlg.showModal();
}
function openLook(look){
  if(!look.length){dlg.close();return load()}
  const l=look[0],g=l.guess;
  sheet.innerHTML=`<div class="head"><h2>${esc(l.bank)} mail to check</h2><p class="soft small">${look.length} left</p></div><p class="soft small">${dayName(l.ts.slice(0,10))}</p>
  <p style="margin:12px 0 6px;font-weight:600">${esc(l.subject)}</p><pre>${esc(l.text)}</pre>${g.foreign?`<p style="margin-top:10px">Paid in foreign currency: ${esc(g.foreign)}. Add it with the rupee amount from your card app.</p>`:""}
  <p class="soft small" style="margin-top:10px">Long numbers are already hidden, so you can copy this text to Claude and ask it to teach Kharcha this format.</p><p class="err" id="err"></p>
  <div class="foot"><button class="btn quiet" id="no">Not a payment</button><button class="btn" id="yes">Add as payment</button></div>`;
  $("#no").onclick=guard(async()=>{await api("look/done",{id:l.id});openLook(look.slice(1))});
  $("#yes").onclick=()=>openTxn({ts:g.ts,amount:g.foreign?0:g.amount,merchant:g.merchant||"",category:g.category||null,direction:g.direction,kind:g.direction==="credit"?"income":"expense",bank:l.bank,acct:g.acct,method:g.method},{look:l.id});
  if(!dlg.open)dlg.showModal();
}

/* ------- settings ------- */
async function drawSet(){
  const sh=S.house_shares, cats=["*",...S.house], ppl=S.people;
  const mac=location.hostname==="localhost"||location.hostname==="127.0.0.1";
  main.innerHTML=`<h2>Settings</h2>
  <h3>Gmail</h3><div class="set">
  ${S.accounts.map(a=>`<div class="line"><span><b>${esc(a.email)}</b><br><span class="soft small">${a.last_error?esc(a.last_error):a.last_sync?"Last read "+new Date(a.last_sync).toLocaleString("en-IN",{day:"numeric",month:"short",hour:"numeric",minute:"2-digit"}):"Not read yet"}</span></span>${mac?`<button class="btn danger" data-rmacc="${esc(a.email)}">Remove</button>`:""}</div>`).join("")}
  ${mac?`<p style="margin-top:12px"><b>Add a Gmail account</b></p><ol class="small"><li>Turn on 2-Step Verification for that Google account, if it is off.</li><li>Open <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer">myaccount.google.com/apppasswords</a>, name it Kharcha, and copy the 16 letters.</li><li>Paste them here. Your normal Gmail password is never used.</li></ol>
  <form class="inline" id="facc"><input name="email" type="email" placeholder="you@gmail.com" aria-label="Gmail address" required><input name="password" type="password" placeholder="16-letter app password" aria-label="App password" autocomplete="off" required><select name="days" aria-label="How far back"><option value="30">Last 30 days</option><option value="90" selected>Last 90 days</option><option value="180">Last 6 months</option><option value="365">Last year</option></select><button class="btn">Add Gmail</button></form>`:`<p class="soft">Gmail accounts can be added or removed only on the Mac.</p>`}</div>
  <h3>People you split with</h3><div class="set">${ppl.map(p=>`<div class="line"><span>${esc(p.name)}${p.flatmate?' <span class="soft">flatmate</span>':""}</span><button class="btn danger" data-rmp="${esc(p.name)}">Remove</button></div>`).join("")}
  <form class="inline" id="fper"><input name="name" placeholder="Name" aria-label="Name" required maxlength="40"><label class="check" style="margin:0"><input type="checkbox" name="flatmate" ${ppl.some(p=>p.flatmate)?"":"checked"}> Flatmate</label><button class="btn">Add person</button></form></div>
  ${ppl.some(p=>p.flatmate)?`<h3>Usual house shares</h3><div class="set"><p class="soft">The percent each flatmate pays. A blank row uses the first row. You can still change any single payment.</p><form id="fsh"><table><tr><th>Expense</th>${ppl.filter(p=>p.flatmate).map(p=>`<th>${esc(p.name)} %</th>`).join("")}</tr>${cats.map(c=>`<tr><td>${c==="*"?"Everything in the house":esc(c)}</td>${ppl.filter(p=>p.flatmate).map(p=>`<td><input inputmode="decimal" data-cat="${esc(c)}" data-per="${esc(p.name)}" aria-label="${esc(c==="*"?"Everything":c)}, ${esc(p.name)} percent" value="${sh[c]&&sh[c][p.name]!=null?sh[c][p.name]:""}"></td>`).join("")}</tr>`).join("")}</table><div class="inline"><button class="btn">Save shares</button></div></form></div>`:""}
  <h3>Cards and accounts</h3><div class="set"><p class="soft">Give each one the name you use in Money Manager.</p>${S.cards.map(c=>`<div class="line"><span>${esc(c.key)}</span><input style="max-width:220px" data-card="${esc(c.key)}" aria-label="Name for ${esc(c.key)}" placeholder="Name" value="${esc(c.name)}"></div>`).join("")||'<p class="soft">They appear here after the first sync.</p>'}</div>
  <h3>Categories</h3><div class="set"><p class="soft">${S.categories.map(esc).join(", ")}</p><form class="inline" id="fcat"><input name="name" placeholder="New category" aria-label="New category" required maxlength="40"><button class="btn">Add category</button></form></div>
  ${S.rules.length?`<h3>Always tagged the same way</h3><div class="set">${S.rules.map(r=>`<div class="line"><span>${esc(r.mkey)}<br><span class="soft small">${esc(r.category)}, for ${esc((r.purpose||"").toLowerCase())}</span></span><button class="btn danger" data-rmr="${esc(r.mkey)}">Forget</button></div>`).join("")}</div>`:""}
  <h3>Use on your phone</h3><div class="set">${mac?`<p>With this on, your phone can open <code>${esc(S.phone.url)}</code> while it is on the same Wi-Fi as this Mac. In Chrome, use Add to Home screen to keep it as an icon. Use it only on Wi-Fi you trust.</p>
  <form class="inline" id="fph"><input name="pin" type="password" inputmode="numeric" placeholder="${S.phone.pin?"New PIN, or leave blank":"Choose a PIN of 6 or more digits"}" aria-label="PIN" autocomplete="new-password"><button class="btn">${S.phone.on?"Update PIN":"Turn on phone access"}</button>${S.phone.on?'<button class="btn quiet" type="button" id="phoff">Turn off</button>':""}</form>`:`<p class="soft">Phone access can be changed only on the Mac.</p>`}</div>
  <h3>Other bank senders</h3><div class="set"><p class="soft">Kharcha reads mail only from the big Indian banks and card issuers. If one of yours is missing, add the part after @ in its address.</p>${S.extra_domains.map(d=>`<div class="line"><span>${esc(d)}</span><button class="btn danger" data-rmd="${esc(d)}">Remove</button></div>`).join("")}<form class="inline" id="fdom"><input name="domain" placeholder="alerts.mybank.in" aria-label="Sender domain" required><button class="btn">Add sender</button></form></div>
  <h3>Your data</h3><div class="set"><p>Everything is in one file on this Mac. A copy is kept for each of the last 14 days it ran.</p><div class="inline"><a class="btn quiet" href="/api/backup.db">Download backup</a><a class="btn quiet" href="/api/export.csv">All payments (CSV)</a></div>${S.skipped.length?`<p class="soft small" style="margin-top:12px">Bank mails skipped: ${S.skipped.map(s=>`${esc(s.bank)}, ${esc(s.reason)} (${s.n})`).join("; ")}</p>`:""}</div>`;
  const F=(id,fn)=>{const f=$(id);if(f)f.onsubmit=e=>{e.preventDefault();const b=f.querySelector("button");b.disabled=true;guard(()=>fn(f.elements))().finally(()=>b.disabled=false)}};
  F("#facc",async e=>{toast("Checking with Gmail");await api("account",{email:e.email.value,password:e.password.value,days:+e.days.value});tab="tag";S=await api("state");S.sync.running=true;drawNav();await draw();toast("Added. Reading your bank mails now.");setTimeout(poll,1500)});
  F("#fper",async e=>{await api("person",{name:e.name.value,flatmate:e.flatmate.checked});load()});
  F("#fsh",async()=>{const o={};main.querySelectorAll("[data-cat]").forEach(i=>{if(i.value.trim()!=="")(o[i.dataset.cat]=o[i.dataset.cat]||{})[i.dataset.per]=parseFloat(i.value)||0});await api("house_shares",{shares:o});toast("Shares saved");load()});
  F("#fcat",async e=>{await api("category",{name:e.name.value});load()});
  F("#fdom",async e=>{await api("domain",{domain:e.domain.value});load()});
  F("#fph",async e=>{await api("phone",{on:true,pin:e.pin.value});toast("Phone access is on");load()});
  if($("#phoff"))$("#phoff").onclick=guard(async()=>{await api("phone",{on:false});toast("Phone access is off");load()});
  main.querySelectorAll("[data-card]").forEach(i=>i.onchange=guard(async()=>{await api("card",{key:i.dataset.card,name:i.value});toast("Saved");S=await api("state")}));
  const rm=(a,p,k,m)=>main.querySelectorAll(`[data-${a}]`).forEach(b=>b.onclick=guard(async()=>{await api(p,{[k]:b.dataset[a]});toast(m);load()}));
  rm("rmacc","account/remove","email","Removed. Its payments stay in your list.");rm("rmp","person/remove","name","Removed");rm("rmr","rule/remove","mkey","Forgotten");rm("rmd","domain/remove","domain","Removed");
}
function askPin(){
  $("#nav").innerHTML="";
  main.innerHTML=`<div class="empty"><h2>Enter your PIN</h2><p>This is the PIN you set on your Mac under Settings, Use on your phone.</p><form class="inline" id="fpin"><input id="pin" type="password" inputmode="numeric" aria-label="PIN" autocomplete="current-password" required><button class="btn">Open</button></form></div>`;
  $("#fpin").onsubmit=e=>{e.preventDefault();guard(async()=>{await api("login",{pin:$("#pin").value});load()})()};$("#pin").focus();
}
document.addEventListener("click",e=>{
  const b=e.target.closest("button");if(!b||dlg.contains(b))return;
  const d=b.dataset;
  if(d.tab){tab=d.tab;if(tab==="all")filt={};drawNav();guard(draw)();scrollTo(0,0)}
  else if(d.id){openTxn(list.find(t=>t.id==d.id),{next:tab==="tag"});dlg.scrollTop=0}
  else if(d.ok)guard(async()=>{await api("accept",{ids:[+d.ok]});load()})();
  else if(d.m){month=shift(month,+d.m);guard(draw)()}
  else if(d.who){who=d.who;guard(draw)()}
  else if(d.f&&d.v!=="Not tagged yet"&&(d.f!=="card"||S.cards.some(c=>c.key===d.v))){filt={[d.f]:d.v};tab="all";drawNav();guard(draw)();scrollTo(0,0)}
});
dlg.addEventListener("click",e=>{if(e.target===dlg)dlg.close()});
dlg.addEventListener("close",()=>{if(S)load()});
$("#add").onclick=()=>S&&openTxn({},{paste:true});
$("#sync").onclick=guard(async()=>{if(!S)return;await api("sync",{});if(S.demo)return toast("Demo: nothing to sync");$("#sync").textContent="Syncing";setTimeout(poll,1200)});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&S&&!dlg.open&&tab!=="set")load()});
load();
</script>
</body>
</html>
'''

# ---------------------------------------------------------------- app
import csv, email, email.header, email.policy, email.utils, hashlib, hmac, imaplib, io, json, os, plistlib, secrets
import shutil, socket, sqlite3, ssl, subprocess, sys, tempfile, threading, time, webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "1.0"
PORT, PHONE_PORT = 8765, 8766
MAC = sys.platform == "darwin"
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
KINDS = ["expense", "income", "refund", "bill", "investment", "settlement"]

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
    con.commit()
    con.close()


def getset(con, k, default=None):
    r = con.execute("select v from settings where k=?", (k,)).fetchone()
    return json.loads(r["v"]) if r else default


def putset(con, k, v):
    con.execute("insert or replace into settings values(?,?)", (k, json.dumps(v)))


def now():
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- passwords (macOS Keychain)
def pw_set(addr, pw):
    if MAC:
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
    if MAC:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", addr, "-w"],
                           text=True, capture_output=True)
        return r.stdout.strip() if r.returncode == 0 else None
    f = HOME / "secrets.json"
    return json.loads(f.read_text()).get(addr) if f.exists() else None


def pw_del(addr):
    if MAC:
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
        if acc["last_sync"]:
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
                        added += take_mail(con, r[1], extra)
                con.commit()
        finally:
            try:
                c.logout()
            except Exception:
                pass
        con.execute("update accounts set last_sync=?, last_error=null, read=read+? where email=?", (now(), len(uids), addr))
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
        return {"added": added, "errors": errors}
    finally:
        sync_state.update(running=False, text="")
        sync_lock.release()


def take_mail(con, raw, extra=None):
    msg = email.message_from_bytes(raw)
    mid = (msg.get("Message-ID") or "").strip() or hashlib.sha256(raw).hexdigest()
    key = hashlib.sha256(mid.encode("utf-8", "replace")).hexdigest()[:32]
    if con.execute("select 1 from seen where msg=?", (key,)).fetchone():
        return 0
    con.execute("insert into seen values(?)", (key,))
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
    kind, out = "skip", ""
    for t in (rich, plain):                 # banks often leave the plain copy empty or cut short
        if t.strip():
            kind, out = read_alert(bank, subject, t, got)
            if kind == "txn" or (kind == "skip" and out in ("otp", "failed", "future")):
                break
    return file_result(con, kind, out, key, bank, subject, rich or plain, got)


def file_result(con, kind, out, key, bank, subject, body, got):
    if kind == "skip":
        con.execute("insert into skipped values(?,?,1) on conflict(bank,reason) do update set n=n+1", (bank, out))
        return 0
    if kind == "look":
        con.execute("insert or ignore into look(msg,ts,bank,subject,text,guess) values(?,?,?,?,?,?)",
                    (key, got.isoformat(timespec="seconds"), bank, mask(to_text(subject))[:200], mask(to_text(body))[:700], json.dumps(out)))
        return 0
    return 1 if add_txn(con, out, key, "gmail") else 0


def is_copy(con, o):
    """Banks often send two mails for one payment."""
    if o.get("ref"):
        r = con.execute("select id from txns where ref=? and amount=? and direction=?", (o["ref"], o["amount"], o["direction"])).fetchone()
        if r:
            return r["id"]
    if o.get("exact"):
        r = con.execute("select id from txns where exact=1 and ts=? and amount=? and acct=? and direction=?",
                        (o["ts"], o["amount"], o["acct"], o["direction"])).fetchone()
        if r:
            return r["id"]
    return None


def add_txn(con, o, key, source):
    if is_copy(con, o):
        return None
    mk = merchant_key(o["merchant"])
    purpose = None
    if o["kind"] in ("expense", "refund") and o.get("category"):
        purpose = "House" if o["category"] in HOUSE else "Gift" if o["category"] == "Gifts" else "Me"
    # Card bills and investments are recognised with certainty and are not spending.
    status = "done" if o["kind"] in ("bill", "investment") else "new"
    cur = con.execute(
        "insert or ignore into txns(source,msg,ts,amount,direction,kind,merchant,raw,mkey,bank,acct,method,ref,exact,category,purpose,status,known,created)"
        " values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (source, key, o["ts"], o["amount"], o["direction"], o["kind"], o["merchant"][:80], o.get("raw"), mk, o.get("bank"), o.get("acct"),
         o.get("method"), o.get("ref"), int(bool(o.get("exact"))), o.get("category"), purpose, status, int(bool(o.get("known"))), now()))
    if not cur.rowcount:
        return None
    tid = cur.lastrowid
    if o["kind"] in ("expense", "refund"):
        rule = con.execute("select * from rules where mkey=?", (mk,)).fetchone()
        if rule:
            apply_rule(con, tid, o["amount"], o["kind"], rule)
        elif purpose == "House":
            set_splits(con, tid, o["amount"], shares=house_shares(con, o.get("category")))
    return tid


def apply_rule(con, tid, amount, kind, rule):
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
                               "category", "purpose", "note", "person", "status", "known")}
        d["splits"] = sp.get(r["id"], {})
        d["mine"] = r["amount"] - sum(d["splits"].values())
        out.append(d)
    return out


def find(con, month=None, status=None, q=None, category=None, purpose=None, card=None, kind=None, person=None, limit=2000):
    w, a = ["1=1"], []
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
    tx = find(con, month=month, limit=100000)
    r = dict(month=month, mine=0, paid=0, others=0, income=0, invested=0, bills=0, untagged=0, by_category={}, by_purpose={}, by_card={})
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
        elif t["kind"] == "income":
            r["income"] += t["amount"]
        elif t["kind"] == "investment":
            r["invested"] += t["amount"] if t["direction"] == "debit" else -t["amount"]
        elif t["kind"] == "bill" and t["direction"] == "debit":
            r["bills"] += t["amount"]
    y, m = map(int, month.split("-"))
    prev = "%04d-%02d" % ((y, m - 1) if m > 1 else (y - 1, 12))
    p = 0
    for t in find(con, month=prev, limit=100000):
        if t["kind"] in ("expense", "refund"):
            p += t["mine"] * (-1 if t["kind"] == "refund" else 1)
    r["prev_mine"] = p
    return r


def balances(con):
    """Positive: they owe you. Negative: you owe them."""
    bal = {r["name"]: 0 for r in con.execute("select name from people")}
    for t in find(con, limit=1000000):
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
        version=VERSION, demo=DEMO, categories=CATEGORIES + getset(con, "my_categories", []), house=HOUSE, purposes=PURPOSES,
        accounts=[dict(r) for r in con.execute("select * from accounts order by added")],
        people=[dict(r) for r in con.execute("select * from people order by flatmate desc, name")],
        cards=[dict(key=k, name=cards.get(k, "")) for k in seen if k],
        months=[r[0] for r in con.execute("select distinct substr(ts,1,7) m from txns order by m desc")],
        to_tag=con.execute("select count(*) from txns where status='new'").fetchone()[0],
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
        con.execute("update txns set ts=?,amount=?,direction=?,kind=?,merchant=?,category=?,purpose=?,note=?,person=?,status='done' where id=?",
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
    for t in find(con, month=month, limit=1000000):
        w.writerow([t["ts"][:10], t["ts"][11:16], safe_cell(t["merchant"]), t["amount"] / 100.0, t["mine"] / 100.0, t["kind"], t["category"] or "", t["purpose"] or "",
                    "; ".join("%s %.2f" % (p, a / 100.0) for p, a in t["splits"].items()), t["person"] or "Me", t["bank"] or "", t["acct"] or "", t["method"] or "", safe_cell(t["note"])])
    return f.getvalue()


def export_mm(con, month):
    """Money Manager import layout: Date, Account, Category, Subcategory, Note, Amount, Income/Expense, Tag, Description."""
    names = {r["key"]: r["name"] for r in con.execute("select * from cards") if r["name"]}
    out = ["\t".join(["Date", "Account", "Category", "Subcategory", "Note", "Amount", "Income/Expense", "Tag", "Description"])]
    for t in reversed(find(con, month=month, limit=1000000)):
        if t["kind"] not in ("expense", "income") or t["status"] != "done" or t["person"]:
            continue
        amt = t["mine"] if t["kind"] == "expense" else t["amount"]
        if not amt:
            continue
        key = ("%s %s" % (t["bank"] or "", t["acct"] or "")).strip()
        d = t["ts"]
        out.append("\t".join([d[5:7] + "/" + d[8:10] + "/" + d[:4], safe_cell(names.get(key) or key or "Cash"), t["category"] or "Other", "", safe_cell(t["merchant"]),
                              "%.2f" % (amt / 100.0), "Income" if t["kind"] == "income" else "Expenses", t["purpose"] or "", safe_cell(t["note"])]))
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
        except (KeyError, ValueError, TypeError, AttributeError) as e:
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
            keys = ("status", "q", "category", "purpose", "card", "kind", "person")
            return self.send(200, find(con, month=month, limit=min(int(q.get("limit", 1000)), 5000), **{k: q.get(k) or None for k in keys}))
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
            raise Oops("For safety, Gmail accounts and phone access can only be changed on the Mac itself.")
        fn = getattr(self, "p_" + p[5:].replace("/", "_"), None) if p.startswith("/api/") else None
        if not fn:
            return self.send(404, {"error": "Not found"})
        r = fn(con, d)
        con.commit()
        self.send(200, r if r is not None else {"ok": True})

    def p_txn(self, con, d):
        return save_txn(con, d)

    def p_txn_delete(self, con, d):
        con.execute("delete from txns where id=?", (int(d["id"]),))

    def p_accept(self, con, d):
        """'Looks right' on payments that already have a suggested tag."""
        n = 0
        for i in d["ids"]:
            n += con.execute("update txns set status='done' where id=? and (category is not null or kind not in ('expense','refund'))", (int(i),)).rowcount
        return {"n": n}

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

    def p_person(self, con, d):
        name = str(d["name"]).strip()[:40]
        if not name:
            raise Oops("Enter a name.")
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
        # Refresh suggestions that nobody has confirmed yet.
        for r in con.execute("select id, amount, category from txns where status='new' and purpose='House'").fetchall():
            set_splits(con, r["id"], r["amount"], shares=house_shares(con, r["category"]))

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
        return {k: (v / 100.0 if k in ("amount", "mine", "paid", "others", "income", "invested", "bills", "prev_mine") else
                    {a: b / 100.0 for a, b in v.items()} if k in ("splits", "by_category", "by_purpose", "by_card") else v) for k, v in o.items()}
    return [rupees(x) for x in o]


def tool_call(con, name, a):
    if name == "month_summary":
        if not re.fullmatch(r"\d{4}-\d{2}", a["month"]):
            raise Oops("month must be YYYY-MM")
        return rupees(summary(con, a["month"]))
    if name == "list_payments":
        t = find(con, month=a.get("month"), status=a.get("status"), q=a.get("search"), category=a.get("category"), limit=max(1, min(int(a.get("limit") or 50), 300)))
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
def loop():
    while True:
        try:
            backup_daily()
        except (OSError, sqlite3.Error):
            pass
        sync_all()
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
        sys.exit("Install is for macOS. Anywhere else, just run: python3 kharcha.py")
    init()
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
            tid = add_txn(con, o, "demo%d" % n, "gmail")
            if tid and (back or d < today - timedelta(days=6)):
                tag = {"Suresh Reddy": ("Rent", "House", {"Rohan": 40}), "Lakshmi K": ("House help", "House", {"Rohan": 50}), "Sunita Devi": ("Family support", "Family", {}),
                       "Manjunath Vegetables": ("Groceries", "House", {"Rohan": 50}), "Truffles Hsr": ("Eating out", "Friends", {"Priya": 50})}.get(o["merchant"])
                if tag:
                    con.execute("update txns set category=?, purpose=? where id=?", (tag[0], tag[1], tid))
                    set_splits(con, tid, o["amount"], shares=tag[2])
                con.execute("update txns set status='done' where id=?", (tid,))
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
        print("Use one of: install, uninstall, demo, connect-claude, disconnect-claude")


if __name__ == "__main__":
    main()
