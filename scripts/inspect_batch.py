import json, sys
sys.path.insert(0, "src")
from quote_verify import QuoteCandidate, Segment, Transcript, verify_candidates
data = json.load(open("tests/fixtures/transcript_interview.json", encoding="utf-8"))
segs = []
for it in data["segments"]:
    st = it.get("char_timestamps")
    segs.append(Segment(seq=it["seq"], text=it["text"], start_ms=it["start_ms"], end_ms=it["end_ms"], char_timestamps=None if st is None else tuple((int(a),int(b)) for a,b in st)))
tr = Transcript(transcript_id=data["transcript_id"], segments=tuple(segs))
cands = [QuoteCandidate(candidate_id=c["candidate_id"], text=c["text"], declared_seq=c["declared_seq"], rank=c["rank"]) for c in data["candidates"]]
kept, stats = verify_candidates(tr, cands)
rows = [(c["candidate_id"], c["expect_keep"], c.get("dup_group")) for c in data["candidates"]]
lines = [f"total={stats['total']} kept={stats['kept']} discarded={stats['discarded_total']} by_reason={stats['discarded']}"]
for v in stats["verdicts"]:
    lines.append(f"{v['candidate_id']:24s} kept={v['kept']!s:5s} reason={str(v['discard_reason']):12s} sim={v['similarity']} dup_of={v['duplicate_of']}")
lines.append("--- kept quotes ---")
for q in sorted(kept, key=lambda x: x.candidate_id):
    lines.append(f"{q.candidate_id:24s} seq={q.start_seq}-{q.end_seq} off={q.start_offset}-{q.end_offset} ms={q.start_ms}-{q.end_ms} src={q.time_source}")
open("evidence/_batch.txt","w",encoding="utf-8").write("\n".join(lines))
print("written")