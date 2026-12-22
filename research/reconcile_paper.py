"""Step 1.4: do the option paper results in state/picks (written live by the phone) match docs/paper.json (the app's book)?
Checks every trade both ways (id, status, entry, exit, net) and the totals; also re-adds the charges from the state files.

Run: .venv/Scripts/python -m research.reconcile_paper
"""
import glob
import json
import os

from optionlab import nifty_orb as no
from warehouse import config


def state_rows():
    out = {}
    for index, ix in no.INDEXES.items():
        for f in sorted(glob.glob(os.path.join(config.ROOT, "state", "picks", "option-%s-*.json" % ix["file"]))):
            d = json.load(open(f, encoding="utf-8"))
            if d.get("status") in ("open", "closed"):
                out["%s-%s" % (ix["id"], d["day"])] = d
    return out


def main():
    S = state_rows()
    book = json.load(open(os.path.join(config.ROOT, "docs", "paper.json"), encoding="utf-8"))
    B = {t["id"]: t for t in book["trades"] if t["kind"] == "option"}
    only_s, only_b = sorted(set(S) - set(B)), sorted(set(B) - set(S))
    diff = []
    for k in sorted(set(S) & set(B)):
        s, b = S[k], B[k]
        for fs, fb in (("status", "status"), ("entry", "entry"), ("exit", "exit"), ("net", "net"), ("lot", "qty")):
            if s.get(fs) != b.get(fb) and not (isinstance(s.get(fs), float) and abs(s[fs] - (b.get(fb) or 0)) < 0.01):
                diff.append((k, fs, s.get(fs), b.get(fb)))
    # charges recomputed from entry/exit with the live charges() function
    ch = [(k, s["charges"], round(no.charges(s["entry"], s["exit"], s["lot"]), 2)) for k, s in S.items()
          if s.get("status") == "closed" and s.get("exit") is not None]
    ch_bad = [x for x in ch if abs(x[1] - x[2]) > 0.05]
    gross_bad = [(k, s["gross"], round((s["exit"] - s["entry"]) * s["lot"], 2)) for k, s in S.items()
                 if s.get("status") == "closed" and abs(s["gross"] - (s["exit"] - s["entry"]) * s["lot"]) > 0.05]
    tot_s = round(sum(s["net"] for s in S.values() if s["status"] == "closed"), 2)
    tot_b = round(sum(b["net"] for b in B.values() if b["status"] == "closed"), 2)
    summ = book["summary"]["option"]
    print("book built %s, last session %s" % (book["built"], book["last_session"]))
    print("state/picks option trades: %d (closed %d) | docs/paper.json option trades: %d | summary says %d"
          % (len(S), sum(s["status"] == "closed" for s in S.values()), len(B), summ["trades"]))
    print("only in state: %s" % (only_s or "none"))
    print("only in book:  %s" % (only_b or "none"))
    print("field mismatches: %d %s" % (len(diff), diff[:10]))
    print("net closed: state %+.2f | book trades %+.2f | book summary %+.2f" % (tot_s, tot_b, summ["realised"]))
    print("gross != (exit-entry)*lot: %d %s" % (len(gross_bad), gross_bad[:5]))
    print("charges != charges(entry, exit, lot): %d %s" % (len(ch_bad), ch_bad[:5]))
    return dict(only_state=only_s, only_book=only_b, diff=diff, tot_state=tot_s, tot_book=tot_b, summary=summ["realised"],
                gross_bad=gross_bad, ch_bad=ch_bad)


if __name__ == "__main__":
    main()
