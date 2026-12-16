"""Keep the rec / prop ledger whole (Dec 16 2026).

python3 ledger.py merge  <from state dir> <into state dir>   copy recs and props that are missing; where both have one, keep the earlier rec
python3 ledger.py covers <new state dir> <old state dir>     exit 0 only if the new one holds every rec and prop in the old one
"""
import sys, os, glob, json, shutil

def files(d, k): return {os.path.basename(f): f for f in glob.glob(f"{d}/{k}/*.json")}
def at(f): return json.load(open(f)).get("rec_at") or "9"

mode, a, b = sys.argv[1:4]
if mode == "merge":
    added = {}
    if not files(a, "rec"): sys.exit("ledger: the backup has no recs")
    for k in ("rec", "prop"):
        os.makedirs(f"{b}/{k}", exist_ok=True); A, B = files(a, k), files(b, k); n = 0
        for name, f in A.items():
            if name not in B: shutil.copy(f, f"{b}/{k}/{name}"); n += 1
            elif k == "rec" and at(f) < at(B[name]): shutil.copy(f, B[name])
        added[k] = n
    print(f"vault: ledger merged, {added['rec']} recs and {added['prop']} props added from the backup")
elif mode == "covers":
    miss = sum(len(set(files(b, k)) - set(files(a, k))) for k in ("rec", "prop"))
    if miss: sys.exit(f"vault: new ledger is missing {miss} entries of the backup - backup kept")
else: sys.exit("ledger: unknown mode")
