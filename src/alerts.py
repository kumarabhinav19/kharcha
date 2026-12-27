# ---------------------------------------------------------------- alert reader
import re, html as _html
from difflib import SequenceMatcher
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
                   r"|reward points on|\bearn\b.{0,30}points|loan account no|mandate has been|limited period|loan of|eligible for", re.I)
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
    (r"\b(?:emi|loan|loans)\b|_emi|bajaj ?fin|home ?credit|housing fin|\bhdb fin|lending|\bnach\b.*fin", "Loan or EMI", None, "ignored"),
    # Card bills come first, so "Amazon Pay ICICI credit card" is a bill and not shopping.
    (r"cred\.(?:club|ccbp|cc)|dreamplug", "CRED (card bill)", None, "bill"),
    (r"credit ?cards?\b|\bsbi ?cards?\b|\bbobcard|\bonecard\b|american express|\bamex\b|\bccbp|\bcc ?pay|ccpay|cc payment|card ?bill|edge ?csb|csb.*rupay",
     "Card bill", None, "bill"),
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
    (r"^cred(?: club)?$|^cred \S+@", "CRED (card bill)", None, "bill"),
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


SHOP_ID = re.compile(r"paytmqr|paytm-|paytm\.|bharatpe|\.rzp@|razorpay|payu|\.cf@|cashfree|eazypay|vyapar|gpay-|merchant|stores?@|\bq\d{6,}@", re.I)


def is_shop(o):
    """A shop, as against money sent to a person or a bank account."""
    if o.get("category") == "Cash":
        return False
    return bool(o.get("category") or o.get("shop") or "card" in (o.get("method") or "").lower() or SHOP_ID.search(o.get("raw") or ""))


def same_payee(want, seen):
    """Loose name match: banks cut names short and spell them differently. The first name must always match."""
    a = [w for w in merchant_key(want).split() if len(w) > 2]
    b = merchant_key(seen).split()
    if not a or not b:
        return False

    def near(x, y):
        return x == y or (min(len(x), len(y)) >= 4 and (x.startswith(y) or y.startswith(x))) or \
            (min(len(x), len(y)) >= 5 and SequenceMatcher(None, x, y).ratio() >= 0.8)
    first = [y for y in b if near(a[0], y)]
    if not first or len(a) == 1:
        return bool(first)
    rest = [y for y in b if y not in first]
    return any(near(x, y) or x.startswith(y) for x in a[1:] for y in rest)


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
        ref, shop = None, False
        raw, vpa = g.get("n1") or g.get("n2") or g.get("m") or "", (g.get("vpa") or "").strip(" .") or None
        if name.startswith("axis_"):
            shop = bool(re.match(r"UPI/P2M|ECOM|POS", raw, re.I))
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
        if k2 and kind in ("expense", "income"):
            kind = k2
        if not ref:
            r = REF.search(text)
            ref = r.group(1) if r else None
        when, exact = parse_when(g.get("date"), g.get("time"), received)
        out = dict(bank=bank, amount=paise, direction=direction, kind=kind, method=method, merchant=merchant,
                   raw=(raw + (" " + vpa if vpa and vpa not in raw else "")).strip()[:140], category=cat, known=known, shop=shop,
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
