import sys
sys.path.insert(0, "src")
import quote_verify as q

print(q.normalize("这个，对吧？就是 嗯 好 的！"))
print(q.char_jaccard("abc", "abd"))
