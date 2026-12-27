"""Joins the files in src/ into kharcha.py, the single file people install. Run it after every change in src/."""
from pathlib import Path
here = Path(__file__).resolve().parent
src = here / "src"
html = (src / "app.html").read_text(encoding="utf-8")
assert "'''" not in html
head = '''#!/usr/bin/env python3
"""Kharcha: a private expense tracker that reads bank alert mails from your own Gmail, on your own Mac.

  python3 kharcha.py demo             try it with invented payments
  python3 kharcha.py install          start it now and every time the Mac starts
  python3 kharcha.py uninstall        stop it (your data stays)
  python3 kharcha.py restore FILE     put a downloaded backup back
  python3 kharcha.py connect-claude   let the Claude desktop app answer questions about it (optional)

This file is made from src/ by build.py. To change the app, edit src/ and run build.py.
It talks only to imap.gmail.com. No other server, no analytics, no extra packages.
Free to use, change and share (MIT licence).
"""
'''
out = head + (src / "alerts.py").read_text(encoding="utf-8") + "\n\nAPP_HTML = r'''" + html + "'''\n\n" + (src / "server.py").read_text(encoding="utf-8")
compile(out, "kharcha.py", "exec")
(here / "kharcha.py").write_text(out, encoding="utf-8")
print("built", len(out), "characters")
