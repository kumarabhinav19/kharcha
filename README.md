# Kharcha

A private expense tracker for people in India who pay through several cards, bank accounts and UPI apps, and are tired of typing every expense by hand.

*Kharcha* (खर्चा) means expense. It reads the payment alerts your banks already email you, lists each expense, and asks one thing: was this for you, the house, family or a friend? It runs on your own Mac. No sign-up, no server, no third-party app.

![Kharcha on a phone, with invented payments](docs/screenshot.png)

## Quick start

You need a Mac, a Gmail account that gets your bank alerts, and about 10 minutes.

### 1. Download it

Press the green **Code** button on this page, choose **Download ZIP**, and unzip it in Downloads. Then open Terminal and run:

```bash
cd ~/Downloads/kharcha-main
```

Or, if you use Git:

```bash
git clone https://github.com/kumarabhinav19/kharcha.git
cd kharcha
```

### 2. Try the demo

It uses invented payments, needs no Gmail and saves nothing. Press Ctrl+C to stop it.

```bash
python3 kharcha.py demo
```

If macOS offers to install developer tools, accept, then run the command again.

### 3. Install it

It opens at http://localhost:8765 and starts with your Mac from then on.

```bash
python3 kharcha.py install
```

### 4. Set it up

Follow the steps on the first screen: your name, people you split with, rent, and then your Gmail.

### 5. Tag your expenses

Each day, open it and tap **Me**, **House** or **Friend**. The **Month** page shows where your money went.

## Why it exists

- **Typing expenses doesn't last.** With many cards and UPI apps, some always get missed.
- **Automatic trackers want your data.** They usually ask for your SMS, your bank login or your mailbox on their servers.
- **No app knows what a payment was for.** A Swiggy order can be yours, shared with a flatmate or bought for a friend. Kharcha finds the payment and leaves that part to you, in one tap.

## What it does

- Reads bank and card alerts from one or more Gmail accounts, every 15 minutes
- Shows yesterday's expenses to tag: **Me**, **House** or **Friend**
- Splits house expenses with your usual shares, and shows who owes whom
- Tags rent and other monthly payments by itself, and reminds you if one hasn't shown up
- Leaves out card bills, transfers between your own accounts, investments, loan EMIs, refunds and money received, so nothing is counted twice
- Opens on your phone over home Wi-Fi, behind a PIN
- Exports to CSV

It is not a budgeting, investment or tax tool. It answers one question: what did I spend this month, and on what?

## Setting it up

You need Python 3.9 or newer, and nothing else. The first screen asks for:

1. **Your name**, as your banks write it, and your UPI IDs
2. **People you split with**, and your usual house shares
3. **Rent and other monthly payments**
4. **Your Gmail**, using an [app password](https://myaccount.google.com/apppasswords), which needs 2-Step Verification. Your normal password is never used.

Turn on email alerts for every card and account you use. Kharcha can only see payments your bank emails about.

**Windows and Linux** are not supported yet. `python3 kharcha.py` may start by hand, but it won't start by itself, and the Gmail app password is kept in a plain file.

| Command | What it does |
|---|---|
| `python3 kharcha.py install` | Install, or update to a newer version. Your data stays |
| `python3 kharcha.py uninstall` | Stop it. Your data stays |
| `python3 kharcha.py restore FILE` | Put a downloaded backup back |
| `python3 kharcha.py connect-claude` | Optional: ask the Claude desktop app about your spending. The payment details it looks up are sent to Anthropic |

## Banks it reads

HDFC, ICICI, Axis, SBI Card, HSBC, Kotak, Bank of Baroda, BOBCARD, Jupiter and Yes Bank. It was tested with sample alerts, not with every real mail, and banks change their wording, so some alerts may not be understood. Those land in a "could not be read fully" list instead of being lost.

To add a bank, a shop or a category, see **[CUSTOMIZE.md](CUSTOMIZE.md)**.

## Privacy and safety

- Your payments stay in one file on your Mac: `~/Library/Application Support/Kharcha/kharcha.db`. It is not encrypted by Kharcha, so keep FileVault on.
- The app connects only to `imap.gmail.com`. It opens your mailbox read-only and searches only for bank senders, except when you use *Find a missing payment*.
- A Gmail app password can technically open the whole mailbox. It is kept in the macOS Keychain, and you can cancel it from your Google account at any time.
- Phone access is off until you turn it on. It is not encrypted, so use it only on Wi-Fi you trust. Never open its port to the internet.

## Good to know

- If you split a payment, only your share counts in your spending. The full amount is under "Left your accounts".
- Refunds don't reduce spending. If an order was cancelled and fully refunded, tap Ignore on the original payment.
- An ATM withdrawal counts as spending. If you also add what you bought with that cash, it counts twice.

## How it is built

One Python file with no extra packages. `src/alerts.py` reads the bank mails, `src/server.py` stores and serves them, `src/app.html` is the page, and `build.py` joins the three into `kharcha.py`.

```bash
python3 build.py
python3 tests/test_alerts.py
python3 tests/test_sanity.py
python3 tests/test_app.py      # stop Kharcha first, it uses the same port
```

## Ideas for later

Windows support, more banks, budgets, reading card statements, other mail providers. Pull requests are welcome. Please never include a real bank mail, name, amount or account number in an issue or a test.

## Credits

The wording of many bank alerts was learned from these public projects: [bank-email-parser](https://github.com/akhilnarang/bank-email-parser), [gmail-txn-parser](https://github.com/akki251/gmail-txn-parser), [expense-tracker](https://github.com/imvikv/expense-tracker) and [Expense-Manager](https://github.com/medhruv7/Expense-Manager). The code here was written separately, with help from Claude.

Not connected to any bank, Google or Money Manager. Provided as it is, without warranty. [MIT licence](LICENSE).
