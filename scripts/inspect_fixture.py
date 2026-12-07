import json, sys
sys.path.insert(0, "src")
from quote_verify import QuoteCandidate, Segment, Transcript, verify_quote

data = json.load(open("tests/fixtures/transcript_interview.json", encoding="utf-8"))
segs = []
for it in data["segments"]:
    st = it.get("char_timestamps")
    segs.append(Segment(seq=it["seq"], text=it["text"], start_ms=it["start_ms"], end_ms=it["end_ms"],
                        char_timestamps=None if st is None else tuple((int(a), int(b)) for a, b in st)))
tr = Transcript(transcript_id=data["transcript_id"], segments=tuple(segs))

bad = 0
for it in data["candidates"]:
    cand = QuoteCandidate(candidate_id=it["candidate_id"], text=it["text"], declared_seq=it["declared_seq"], rank=it["rank"])
    v = verify_quote(tr, cand)
    ok = v.kept == it["expect_keep"]
    msg = ""
    if v.kept and "expect" in it:
        e = it["expect"]
        q = v.quote
        for k in ("start_seq", "end_seq", "start_offset", "end_offset"):
            if getattr(q, k) != e[k]:
                ok = False
                msg += f" {k} got={getattr(q,k)} want={e[k]}"
        if abs(q.start_ms - e["start_ms"]) > 1000 or abs(q.end_ms - e["end_ms"]) > 1000:
            msg += f" ms got=({q.start_ms},{q.end_ms}) want=({e['start_ms']},{e['end_ms']}) src={q.time_source}"
    if not ok:
        bad += 1
    print(f"{it['candidate_id']:26s} keep={v.kept!s:5s} want={it['expect_keep']!s:5s} reason={str(v.discard_reason):12s} sim={v.similarity} {msg}")
print("MISMATCH", bad)
