# Make it your own

## Without touching the code

All of this is in **Settings**:

| You want to | Use |
|---|---|
| Add a category | Categories |
| Change who pays how much | Usual house shares |
| Tag rent, maid or society dues by itself | Monthly fixed payments |
| Always tag a shop the same way | Open a payment and tick **Always tag** |
| Never see a payee again | **Always ignore** |
| Read a bank that isn't covered | Other bank senders |
| Give a card a friendly name | Cards and accounts |

## Changing the code

Edit the files in `src/`, never `kharcha.py`, which is rebuilt each time. Then:

    python3 build.py
    python3 tests/test_alerts.py
    python3 kharcha.py demo         # look at it
    python3 kharcha.py install      # use it

### Add a shop

In `src/alerts.py`, add a line to `KNOWN`: words to look for, the name to show, the category, and `None`.

```python
(r"nandini", "Nandini", "Groceries", None),
```

Use `"ignored"` in place of `None` to always leave something out.

### Add a bank

1. In `src/alerts.py`, add the part after @ in the bank's address to `BANK_DOMAINS`:

   ```python
   "tinybank.example": "Tiny Bank",
   ```

2. Many banks use similar wording, so try it now. If the mail still isn't understood, add a line to `PATTERNS`. For a mail that says *"Hello! INR 910.00 was charged to Tiny Card 1212 by BOOK CORNER on 05-08-2026"*:

   ```python
   _p("tiny_card", rf"{AMT} was charged to Tiny Card {ACC} by {M} on {DATE}{TIME}", D, "expense", "Credit card"),
   ```

   The building blocks are `AMT` (amount), `ACC` (last digits), `M` (shop), `DATE` and `TIME`. `D` is money out and `C` is money in. The type is `expense`, `income`, `refund`, `bill` or `investment`.

3. Add an invented sample to `tests/test_alerts.py`.
4. Install, then press **Read again** in Settings, so older mails are read with the new pattern.

### Change categories

In `src/server.py`, `CATEGORIES` is the full list and `HOUSE` holds the ones split with flatmates by default. If you rename one, rename it in `KNOWN` too.

### Other settings in `src/server.py`

| Name | Meaning |
|---|---|
| `SYNC_EVERY` | Seconds between checks. 15 minutes by default |
| `PORT`, `PHONE_PORT` | Change these if another program uses them |
| `COUNTED` | What counts as spending. By default, only the type Spending |

### Change the look

Colours are at the top of `src/app.html`, once for light mode and once for dark mode.

## Ask an AI to do it

This works well with Claude Code or similar tools. Open this folder and ask, for example: *"Add support for this bank alert, with a test. Here is the text, with my name and numbers changed."* Hide personal details first.
