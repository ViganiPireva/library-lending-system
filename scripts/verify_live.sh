#!/usr/bin/env bash
# End-to-end verification against a live uvicorn at 127.0.0.1:8765.
# Uses curl exclusively. Mirrors the 18 checks the user requested.

BASE="http://127.0.0.1:8765/api/v1"
FAILS=0
# Project-relative tmp dir: works for both Git-Bash curl and Windows python.exe.
TMP="./.verify_tmp"
rm -rf "$TMP"
mkdir -p "$TMP"
trap 'rm -rf "$TMP"' EXIT

pass() { echo "PASS $1"; }
fail() { echo "FAIL $1${2:+ -- $2}"; FAILS=$((FAILS+1)); }

# Send a request and capture body + status. Args: METHOD URL [JSON_BODY]
# Writes body to $TMP/body and status to $TMP/status.
req() {
  local method=$1 url=$2 body=${3:-}
  if [ -n "$body" ]; then
    curl -s -o "$TMP/body" -w '%{http_code}' -X "$method" \
         -H 'Content-Type: application/json' \
         -d "$body" "$url" > "$TMP/status"
  else
    curl -s -o "$TMP/body" -w '%{http_code}' -X "$method" "$url" > "$TMP/status"
  fi
}

# 1. Health exact body
req GET "$BASE/health"
status=$(cat "$TMP/status"); body=$(cat "$TMP/body")
if [ "$status" = "200" ] && [ "$body" = '{"status":"ok","library":"open"}' ]; then
  pass "1. health exact body + 200"
else
  fail "1. health exact body + 200" "status=$status body=$body"
fi

# 2. Books list paginated, total > 0
req GET "$BASE/books?page=1&page_size=5"
status=$(cat "$TMP/status")
count=$(python -c "import json,sys; print(len(json.load(open('$TMP/body'))))")
if [ "$status" = "200" ] && [ "$count" -gt 0 ]; then
  pass "2. books list paginated total>0 (got $count)"
else
  fail "2. books list paginated" "status=$status count=$count"
fi

# 3. Get a valid book with embedded category + authors
req GET "$BASE/books/13"
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if isinstance(b.get('category'), dict) and isinstance(b.get('authors'), list) and len(b['authors'])>=2 else f'bad: {b}')
")
if [ "$ok" = "ok" ]; then
  pass "3. GET book id=13 embeds category + 2 authors (Grand Design)"
else
  fail "3. GET book id=13" "$ok"
fi

# 4. 404 with structured error body
req GET "$BASE/books/99999"
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b.get('error',{}).get('code') == 'not_found' else f'bad: {b}')
")
if [ "$status" = "404" ] && [ "$ok" = "ok" ]; then
  pass "4. GET /books/99999 -> 404 structured error"
else
  fail "4. 404 structured" "status=$status detail=$ok"
fi

# 5. POST a valid book -> 201
req POST "$BASE/books" '{"title":"Live Curl Test","isbn":"1112223334440","category_id":5,"total_copies":2,"published_year":2024,"author_ids":[8]}'
status=$(cat "$TMP/status")
NEW_BOOK_ID=$(python -c "import json; print(json.load(open('$TMP/body'))['id'])")
if [ "$status" = "201" ] && [ -n "$NEW_BOOK_ID" ]; then
  pass "5. POST /books -> 201 (id=$NEW_BOOK_ID)"
else
  fail "5. POST /books -> 201" "status=$status body=$(cat $TMP/body)"
fi

# 6. PATCH partial body
req PATCH "$BASE/books/$NEW_BOOK_ID" '{"total_copies":7}'
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b['total_copies']==7 and b['title']=='Live Curl Test' and b['isbn']=='1112223334440' else f'bad: {b}')
")
if [ "$status" = "200" ] && [ "$ok" = "ok" ]; then
  pass "6. PATCH partial: only total_copies changed, others preserved"
else
  fail "6. PATCH partial" "status=$status detail=$ok"
fi

# 7. DELETE book with active loans -> 409. Book id=2 (Animal Farm) has Alice's active loan.
req DELETE "$BASE/books/2"
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b.get('error',{}).get('code') == 'conflict' else f'bad: {b}')
")
if [ "$status" = "409" ] && [ "$ok" = "ok" ]; then
  pass "7. DELETE /books/2 (active loan) -> 409 conflict"
else
  fail "7. DELETE book active-loan 409" "status=$status detail=$ok"
fi

# 8. DELETE member with active loans -> 409. Member id=1 (Alice) has 3 active loans.
req DELETE "$BASE/members/1"
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
e = b.get('error',{})
print('ok' if e.get('code') == 'conflict' and 'active' in e.get('message','').lower() else f'bad: {b}')
")
if [ "$status" = "409" ] && [ "$ok" = "ok" ]; then
  pass "8. DELETE /members/1 (active loans) -> 409 conflict"
else
  fail "8. DELETE member active-loan 409" "status=$status detail=$ok"
fi

# 9. POST /loans with an inactive member -> 400 + member_inactive. Member id=9 (Ian) is inactive.
FUTURE=$(python -c "from datetime import date,timedelta; print((date.today()+timedelta(days=14)).isoformat())")
req POST "$BASE/loans" "{\"member_id\":9,\"book_id\":1,\"due_date\":\"$FUTURE\"}"
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b.get('error',{}).get('code') == 'member_inactive' else f'bad: {b}')
")
if [ "$status" = "400" ] && [ "$ok" = "ok" ]; then
  pass "9. POST /loans inactive member -> 400 member_inactive"
else
  fail "9. inactive member" "status=$status detail=$ok"
fi

# 10. POST /loans when book has no copies left -> 409.
# Book id=12 (Universe in a Nutshell, total_copies=2) has 1 active loan in seed.
# Borrow it once to fill capacity, then try again -> 409 no_copies_available.
req POST "$BASE/members" '{"full_name":"Capacity Tester","email":"cap@example.com"}'
CAP_MID=$(python -c "import json; print(json.load(open('$TMP/body'))['id'])")
req POST "$BASE/loans" "{\"member_id\":$CAP_MID,\"book_id\":12,\"due_date\":\"$FUTURE\"}"
# Now 2/2 active. Next attempt should 409.
req POST "$BASE/loans" "{\"member_id\":$CAP_MID,\"book_id\":12,\"due_date\":\"$FUTURE\"}"
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b.get('error',{}).get('code') == 'no_copies_available' else f'bad: {b}')
")
if [ "$status" = "409" ] && [ "$ok" = "ok" ]; then
  pass "10. POST /loans no copies -> 409 no_copies_available"
else
  fail "10. no copies 409" "status=$status detail=$ok"
fi

# 11. POST /loans/{id}/return on an already-returned loan -> 409 already_returned.
# Create a fresh loan, return it, then try to return again.
req POST "$BASE/loans" "{\"member_id\":$CAP_MID,\"book_id\":1,\"due_date\":\"$FUTURE\"}"
RET_LID=$(python -c "import json; print(json.load(open('$TMP/body'))['id'])")
req POST "$BASE/loans/$RET_LID/return"   # first return -> 200
req POST "$BASE/loans/$RET_LID/return"   # second return -> 409
status=$(cat "$TMP/status")
ok=$(python -c "
import json
b = json.load(open('$TMP/body'))
print('ok' if b.get('error',{}).get('code') == 'already_returned' else f'bad: {b}')
")
if [ "$status" = "409" ] && [ "$ok" = "ok" ]; then
  pass "11. POST /loans/{id}/return already returned -> 409 already_returned"
else
  fail "11. already returned" "status=$status detail=$ok"
fi

# 12. GET /loans?status=overdue -> only overdue items.
req GET "$BASE/loans?status=overdue&page_size=100"
ok=$(python -c "
import json
d = json.load(open('$TMP/body'))
items = d['items']
print('ok' if items and all(it['status']=='overdue' for it in items) else f'bad: {d}')
")
if [ "$ok" = "ok" ]; then
  pass "12. /loans?status=overdue returns only overdue ($(python -c "import json;print(json.load(open('$TMP/body'))['total'])") items)"
else
  fail "12. status=overdue filter" "$ok"
fi

# 13. /books/search composing q + category_id + author_id.
# q=clean, category_id=5 (Technology), author_id=8 (Robert C. Martin) -> Clean Code + Clean Architecture (2 hits)
req GET "$BASE/books/search?q=clean&category_id=5&author_id=8&page=1&page_size=10"
ok=$(python -c "
import json
d = json.load(open('$TMP/body'))
titles = {it['title'] for it in d['items']}
print('ok' if d['total']==2 and titles == {'Clean Code','Clean Architecture'} else f'bad: total={d[\"total\"]} titles={titles}')
")
if [ "$ok" = "ok" ]; then
  pass "13. search composes q+category_id+author_id (Clean Code + Clean Architecture)"
else
  fail "13. search compose filters" "$ok"
fi

# 14. /books/search?page=9999 -> empty items, correct total preserved.
# Capture the current real total first (so this is robust to other tests adding books).
req GET "$BASE/books/search?page=1&page_size=10"
REAL_TOTAL=$(python -c "import json; print(json.load(open('$TMP/body'))['total'])")
req GET "$BASE/books/search?page=9999&page_size=10"
status=$(cat "$TMP/status")
ok=$(python -c "
import json, math
d = json.load(open('$TMP/body'))
real = $REAL_TOTAL
expected_pages = math.ceil(real / 10) if real > 0 else 0
ok = (d['items'] == [] and d['total'] == real and d['total_pages'] == expected_pages and d['page'] == 9999)
print('ok' if ok else f'bad: {d} (real_total={real})')
")
if [ "$status" = "200" ] && [ "$ok" = "ok" ]; then
  pass "14. search page=9999 -> 200, items=[], total=$REAL_TOTAL preserved"
else
  fail "14. page beyond total_pages" "status=$status $ok"
fi

# 15. /books/search?sort_by=popularity&sort_order=desc.
# Top 2 all-time should be 1984 and Sapiens (3 loans each in seed).
req GET "$BASE/books/search?sort_by=popularity&sort_order=desc&page_size=2"
ok=$(python -c "
import json
d = json.load(open('$TMP/body'))
titles = {it['title'] for it in d['items']}
print('ok' if titles == {'1984','Sapiens'} else f'bad top2: {titles}')
")
if [ "$ok" = "ok" ]; then
  pass "15. /books/search sort_by=popularity desc top2 = {1984, Sapiens}"
else
  fail "15. popularity sort" "$ok"
fi

# 16. /reports/top-borrowers?limit=3.
req GET "$BASE/reports/top-borrowers?limit=3"
ok=$(python -c "
import json
d = json.load(open('$TMP/body'))
names = [(it['member']['full_name'], it['total_loans']) for it in d]
print('ok' if names == [('Alice Johnson',7),('Bob Smith',6),('Charlie Brown',4)] else f'bad: {names}')
")
if [ "$ok" = "ok" ]; then
  pass "16. /reports/top-borrowers?limit=3 = [Alice(7), Bob(6), Charlie(4)]"
else
  fail "16. top-borrowers" "$ok"
fi

# 17. /reports/overdue-loans returns all overdue with days_overdue computed.
req GET "$BASE/reports/overdue-loans?page_size=100"
ok=$(python -c "
from datetime import date
import json
d = json.load(open('$TMP/body'))
today = date.today()
problems = []
if not d: problems.append('empty list')
for it in d:
    if (today - date.fromisoformat(it['due_date'])).days != it['days_overdue']:
        problems.append(f'bad days_overdue for loan {it[\"loan_id\"]}')
    if not (it['member_name'] and it['book_title']):
        problems.append(f'missing join field for loan {it[\"loan_id\"]}')
print('ok' if not problems else 'bad: '+';'.join(problems))
")
if [ "$ok" = "ok" ]; then
  pass "17. /reports/overdue-loans: $(python -c "import json;print(len(json.load(open('$TMP/body'))))") items, days_overdue correct, joins populated"
else
  fail "17. overdue-loans" "$ok"
fi

# 18. README.md ## Notes section first line is exactly: lighthouse
first=$(python -c "
import re
with open('README.md','r',encoding='utf-8') as f: s=f.read()
m = re.search(r'(?m)^## Notes\s*\n+(.+)', s)
print(m.group(1) if m else 'NOT FOUND')
")
if [ "$first" = "lighthouse" ]; then
  pass "18. README ## Notes first line = lighthouse"
else
  fail "18. README lighthouse line" "first line was: '$first'"
fi

echo
echo "FAILS: $FAILS"
exit $FAILS
