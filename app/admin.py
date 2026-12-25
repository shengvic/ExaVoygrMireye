"""Owner's tools. Run inside the api container: python -m app.admin stats

  stats                     keys, usage by month and sales
  grant KEY_ID CREDITS      add purchased credits by hand, for example after a bank transfer
  monthly KEY_ID CREDITS    change a key's free monthly credits
  revoke KEY_ID             stop a key working
"""
import os
import sys
import time

from .accounts import Accounts


def main(argv):
    a = Accounts(os.environ.get("TOADO_APP_DB", "data/app.db"))
    cmd, args = (argv[0] if argv else "help"), argv[1:]
    known = lambda kid: a.db.execute("SELECT 1 FROM keys WHERE id=?", (kid,)).fetchone() or sys.exit(f"No key with ID {kid}.")
    if cmd == "stats":
        keys, live, bal = a.db.execute("SELECT count(*), sum(revoked IS NULL), sum(balance) FROM keys").fetchone()
        print(f"keys: {keys} ({live or 0} active), unspent purchased credits: {bal or 0}")
        print("month    keys  requests  free credits  paid credits")
        for m, k, r, c, p in a.db.execute("SELECT month, count(*), sum(requests), sum(credits), sum(paid) FROM usage GROUP BY month ORDER BY month DESC LIMIT 12"):
            print(f"{m}  {k:5}  {r:8}  {c:12}  {p:12}")
        print("sales by currency (refunded orders left out):")
        for cur, n, amt, cr in a.db.execute("SELECT currency, count(*), sum(amount), sum(credits) FROM purchases WHERE refunded IS NULL GROUP BY currency"):
            print(f"  {cur or 'manual'}: {n} orders, {(amt or 0) / 100:.2f}, {cr} credits")
    elif cmd == "grant" and len(args) == 2:
        known(args[0])
        print(a.add_purchase(f"manual_{int(time.time() * 1000)}", args[0], "manual", "manual", int(args[1])), "balance:", a.balance(args[0]))
    elif cmd == "monthly" and len(args) == 2:
        known(args[0])
        a.db.execute("UPDATE keys SET monthly=? WHERE id=?", (int(args[1]), args[0]))
        print("done")
    elif cmd == "revoke" and len(args) == 1:
        known(args[0])
        a.revoke(args[0])
        print("revoked")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
