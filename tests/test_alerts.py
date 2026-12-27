"""The alert reader against short samples in the wording banks use. Every name, number and amount is invented."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from alerts import *

NOW = datetime(2026, 8, 20, 18, 0)
# bank, text, rupees, direction, kind, last digits, name starts with, date, reference
PAYMENTS = [
    ("HDFC", "Rs.312.50 is debited from your HDFC Bank Credit Card ending 6110 towards ZEPTO on 19 Aug, 2026 at 08:05:09.", 312.5, "debit", "expense", "6110", "Zepto", "2026-08-19T08:05:09", None),
    ("HDFC", "Thank you for using your HDFC Bank Debit Card ending 6111 for Rs 1,860.00 at PYU*BLUE LAMP on 17-08-2026 20:10:11.", 1860, "debit", "expense", "6111", "Blue Lamp", "2026-08-17T20:10:11", None),
    ("HDFC", "Rs.75.00 has been debited from account **6112 to VPA teastall.k@okaxis KAVERI TEA on 18-08-26. Your UPI transaction reference number is 811100000001.", 75, "debit", "expense", "6112", "Kaveri Tea", "2026-08-18", "811100000001"),
    ("HDFC", "Rs.2500.00 is debited from your account ending 6112 towards VPA fund@validhdfc (ZERODHA BROKING) on 18-08-26. UPI transaction reference no.: 811100000002.", 2500, "debit", "investment", "6112", "Zerodha", "2026-08-18", "811100000002"),
    ("HDFC", "Rs. 640.00 is successfully credited to your account **6112 by VPA nila@okicici NILA THOMAS on 16-08-26. Your UPI transaction reference number is 811100000003.", 640, "credit", "income", "6112", "Nila", "2026-08-16", "811100000003"),
    ("HDFC", "<p>Rs.88.00 has been debited from your RuPay Credit Card (ending 6110)</p><p>Paid to bigbasket@axisbank</p><p>Date: 15-08-26</p>UPI Transaction Reference Number: 811100000004", 88, "debit", "expense", "6110", "BigBasket", "2026-08-15", "811100000004"),
    ("HDFC", "Rs.54.00 has been debited from your RuPay Credit Card XX6110 Paid to paytmqr700020003131@paytm Date: 15-08-26", 54, "debit", "expense", "6110", "Shop QR 3131", "2026-08-15", None),
    ("HDFC", "Rs.8100.00 has been debited from account **6112 to VPA cred.club@axisb CRED on 14-08-26.", 8100, "debit", "bill", "6112", "CRED", "2026-08-14", None),
    ("HDFC", "Rs.3000.00 has been withdrawn from your account **6112 using your Debit Card at ATM MG ROAD on 13-08-2026 09:30:00.", 3000, "debit", "expense", "6112", "ATM cash", "2026-08-13T09:30:00", None),
    ("HDFC", "Rs.7000.00 has been debited from account **6112 to account **7001 (IMPS) on 12-08-26. IMPS Ref No. 811100000005.", 7000, "debit", "expense", "6112", "Account ending 7001", None, "811100000005"),
    ("HDFC", "A refund of Rs 1,120.00 from NYKAA has been credited to your HDFC Bank Credit Card ending 6110 on 11-08-2026.", 1120, "credit", "refund", "6110", "Nykaa", "2026-08-11", None),
    ("HDFC", "Payment of Rs. 8,100.00 has been received towards your HDFC Bank Credit Card ending 6110 on 14-08-2026.", 8100, "credit", "bill", "6110", "HDFC card bill", "2026-08-14", None),
    ("ICICI", "Your ICICI Bank Credit Card XX6220 has been used for a transaction of INR 199.00 on Aug 18, 2026 at 07:45:30. Info: SPOTIFY.", 199, "debit", "expense", "6220", "Spotify", "2026-08-18T07:45:30", None),
    ("ICICI", "ICICI Bank Acct XX622 debited for Rs 430.00 on 17-Aug-26; UBER credited. UPI:811100000006.", 430, "debit", "expense", "622", "Uber", "2026-08-17", "811100000006"),
    ("ICICI", "Your ICICI Bank Account XX622 has been credited with INR 52,000.00 on 01-Aug-26. Info: NEFT-X1-GREENLEAF.", 52000, "credit", "income", "622", "NEFT", "2026-08-01", None),
    ("ICICI", "You have made an online NEFT payment of Rs. 9,250.00 towards OMKAR JOSHI on Aug 10, 2026 at 06:05 p.m. from your ICICI Bank Savings Account XXXX6222.", 9250, "debit", "expense", "6222", "Omkar", "2026-08-10T18:05:00", None),
    ("ICICI", "We have received payment of Rs 2210 for your ICICI Bank Credit Card Account XX 6220 on August 09,2026.", 2210, "credit", "bill", "6220", "ICICI card bill", "2026-08-09", None),
    ("Axis", "Transaction Amount: INR 265 Merchant Name: Dominos Axis Bank Credit Card No. XX6330 Date & Time: 16-08-2026, 21:01:02 IST", 265, "debit", "expense", "6330", "Domino", "2026-08-16T21:01:02", None),
    ("Axis", "Amount Debited: INR 140.00 Account Number: XX6331 Date & Time: 16-08-26, 12:13:14 IST Transaction Info: UPI/P2M/811100000007/RAPIDO If this was not you, call us.", 140, "debit", "expense", "6331", "Rapido", "2026-08-16T12:13:14", "811100000007"),
    ("Axis", "Your A/c no. XX6331 has been debited with INR 15500.00 on 05-08-2026 10:00:01 IST by NEFT/IR/A1/K.", 15500, "debit", "expense", "6331", "Bank transfer", "2026-08-05T10:00:01", None),
    ("Axis", "INR 25.00 has been credited to A/c no. XX6331 on 04-08-26 at 04:05:06 IST. Reference no. - IMPS/P2A/811100000008/MEHUL", 25, "credit", "income", "6331", "Mehul", "2026-08-04T04:05:06", "811100000008"),
    ("SBI Card", "Rs.1,340.00 spent on your SBI Credit Card ending 6440 at DECATHLON on 15/08/26.", 1340, "debit", "expense", "6440", "Decathlon", "2026-08-15", None),
    ("SBI Card", "Rs.58.00 spent on your SBI Credit Card ending with 6440 at BMRC on 15-08-26 via UPI (Ref No. 811100000009).", 58, "debit", "expense", "6440", "Metro", "2026-08-15", "811100000009"),
    ("HSBC", "Your HSBC Credit Card xx6550 was used for a transaction of INR 720.00 at BOOKMYSHOW on 14/08/26.", 720, "debit", "expense", "6550", "BookMyShow", "2026-08-14", None),
    ("HSBC", "Your account XXXXXX6551 is debited for INR 4,000.00 on 06AUG26 towards GROWW via NEFT.", 4000, "debit", "investment", "6551", "Groww", "2026-08-06", None),
    ("HSBC", "INR 333.00 has been debited from your account XXXXXX6551 on 07AUG26 for UPI payment to CORNER BAKERY. UPI Ref 811100000010.", 333, "debit", "expense", "6551", "Corner Bakery", "2026-08-07", "811100000010"),
    ("Kotak", "You have successfully made a UPI payment of Rs. 215.00 towards GANGA FRUITS through the Kotak App.", 215, "debit", "expense", "", "Ganga Fruits", None, None),
    ("Kotak", "Rs. 980.00 spent at PAPER MOON on 08/08/2026 at 19:20:21 using your Kotak Credit Card xx6660.", 980, "debit", "expense", "6660", "Paper Moon", "2026-08-08T19:20:21", None),
    ("BOBCARD", "Thank you for using your BOBCARD **6770 for a transaction of INR 415.00 at RED KITE on 07-08-2026.", 415, "debit", "expense", "6770", "Red Kite", "2026-08-07", None),
    ("Bank of Baroda", "Rs.36.00 Dr. from A/C XXXXXX6880 and Cr. to flowerlady@ybl. Ref:811100000011.", 36, "debit", "expense", "6880", "Flowerlady", None, "811100000011"),
    ("Jupiter", "<td>You paid</td><td>₹152.00</td><td>Paid to</td><td>Hill View Stores hill@ybl</td><td>Date</td><td>06 Aug 2026</td>Bank reference Number 811100000012", 152, "debit", "expense", "", "Hill View", "2026-08-06", "811100000012"),
    ("Yes Bank", "INR 77.00 has been spent on your YES BANK Credit Card ending with 6990 at LIME SODA on 05-08-2026 at 04:15:00 pm.", 77, "debit", "expense", "6990", "Lime Soda", "2026-08-05T16:15:00", None),
    ("HDFC", "Sent Rs.65.00\nFrom HDFC Bank A/C *6112\nTo BLINKIT\nOn 04/08/26\nRef 811100000013", 65, "debit", "expense", "6112", "Blinkit", "2026-08-04", "811100000013"),
    ("Axis", "INR 91.00 debited\nA/c no. XX6331\n03-08-26, 11:12:13\nUPI/P2M/811100000014/SWIGGY\nNot you?", 91, "debit", "expense", "6331", "Swiggy", "2026-08-03T11:12:13", "811100000014"),
    ("HDFC", "Rs.6400.00 has been debited from account **6112 to VPA pay@ybl BAJAJ FINANCE LTD on 02-08-26.", 6400, "debit", "ignored", "6112", "Loan or EMI", "2026-08-02", None),
]
NOT_PAYMENTS = [
    ("HDFC", "271828 is your OTP for a payment of Rs. 650.00 at MYNTRA."),
    ("Axis", "Your transaction of INR 5,100 at CROMA on Axis Bank Credit Card no. XX6330 was declined."),
    ("ICICI", "Rs 299 will be debited from your account on 01-Sep-26 for your mandate."),
    ("ICICI", "You are eligible for a loan of Rs 1,00,000. Apply now."),
    ("HSBC", "Earn points on every Rs. 100 spent."),
    ("HDFC", "Your statement is ready. Total amount due Rs 4,321.00. Ignore if already paid."),
]
bad = 0
for bank, text, rs, direction, kind, acct, name, when, ref in PAYMENTS:
    st, o = read_alert(bank, "Alert", text, NOW)
    got = (st,) if st != "txn" else (o["amount"], o["direction"], o["kind"], o["acct"], o["merchant"].lower().startswith(name.lower()), not when or o["ts"].startswith(when), not ref or o["ref"] == ref)
    if got != (round(rs * 100), direction, kind, acct, True, True, True):
        bad += 1
        print("WRONG", text[:70], got, o)
for bank, text in NOT_PAYMENTS:
    if read_alert(bank, "Alert", text, NOW)[0] != "skip":
        bad += 1
        print("SHOULD BE SKIPPED", text)
st, o = read_alert("ICICI", "Alert", "Your ICICI Bank Credit Card XX6220 has been used for a transaction of USD 12.00 on Aug 18, 2026 at 07:45:30. Info: HOSTING.", NOW)
bad += not (st == "look" and o["foreign"] == "USD 12.00")
for sender, bank in (("a@hdfcbank-secure.com", None), ('"alerts@hdfcbank.net" <x@evil.example>', None), ("alerts@hdfcbank.net.evil.example", None), ("HSBC <x@mail.hsbc.co.in>", "HSBC")):
    bad += bank_for(sender) != bank
print(len(PAYMENTS), "payments,", len(NOT_PAYMENTS), "other mails, problems:", bad)
sys.exit(bool(bad))
