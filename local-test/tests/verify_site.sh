#!/usr/bin/env bash
# 本地验收：bash tests/verify.sh [base_url]   （需要服务以 HENGCE_ADMIN_EMAILS=admin@test.local 启动）
B=${1:-http://127.0.0.1:8765}
J='Content-Type: application/json'
pass(){ echo "PASS  $1"; }; fail(){ echo "FAIL  $1  ($2)"; }
chk(){ [ "$2" = "$3" ] && pass "$1" || fail "$1" "got $2 want $3"; }
T=$(mktemp -d); U=$T/user.jar; A=$T/admin.jar; V=$T/anon.jar
E="tester$(date +%s)@test.local"; PW="Test-$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
APW="Adm-$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"

chk "未登录首页 200" "$(curl -s -o $T/home.html -w '%{http_code}' -c $V -b $V $B/)" 200
grep -q '¥2,299' $T/home.html && grep -q '¥0' $T/home.html && pass "首页含两档定价" || fail "首页含两档定价" ""
python3 - "$T/home.html" <<'PY'
import os, sys
text = open(sys.argv[1], encoding="utf-8", errors="ignore").read().lower()
terms = [part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip()]
raise SystemExit(0 if not terms or all(part.lower() not in text for part in terms) else 1)
PY
[ $? -eq 0 ] && pass "首页无禁用词" || fail "首页无禁用词" ""
chk "未登录 /app 跳登录(302)" "$(curl -s -o /dev/null -w '%{http_code}' -b $V $B/app)" 302
chk "未登录 问答 401" "$(curl -s -o /dev/null -w '%{http_code}' -b $V -H "$J" -d '{"question":"中英人寿爱守护C款重大疾病保险的保障计划是什么？"}' $B/api/chat)" 401
chk "未登录 测算 401" "$(curl -s -o /dev/null -w '%{http_code}' -b $V -H "$J" -d '{"age":35,"slots":{"annual_income":50,"annual_expense":20,"retire_age":60}}' $B/api/advisor-gap)" 401
chk "未登录 /admin 跳登录(302)" "$(curl -s -o /dev/null -w '%{http_code}' -b $V $B/admin)" 302
chk "未登录 管理数据 401" "$(curl -s -o /dev/null -w '%{http_code}' -b $V $B/api/admin/stats)" 401
curl -s -b $V -c $V -H "$J" -d '{"name":"pricing_view"}' $B/api/track >/dev/null

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cap() { python3 -c 'import json,sys; sys.path.insert(0,sys.argv[1]); from tests.captcha_helper import stamp; print(json.dumps(stamp(sys.argv[2], json.loads(sys.argv[3]))))' "$ROOT" "$B" "$1"; }
chk "注册 200" "$(curl -s -o /dev/null -w '%{http_code}' -c $U -b $U -H "$J" -d "$(cap "{\"email\":\"$E\",\"password\":\"$PW\",\"consent\":true}")" $B/api/register)" 200
chk "重复注册不泄露" "$(curl -s -o $T/dup.json -w '%{http_code}' -H "$J" -d "$(cap "{\"email\":\"$E\",\"password\":\"$PW\",\"consent\":true}")" $B/api/register)" 200
! grep -q '已注册' $T/dup.json && pass "重复注册文案不确认邮箱" || fail "重复注册文案" "$(cat $T/dup.json)"
chk "错误密码 401" "$(curl -s -o /dev/null -w '%{http_code}' -H "$J" -d "$(cap "{\"email\":\"$E\",\"password\":\"wrong-pass\"}")" $B/api/login)" 401
rm -f $U; chk "登录 200" "$(curl -s -o /dev/null -w '%{http_code}' -c $U -b $U -H "$J" -d "$(cap "{\"email\":\"$E\",\"password\":\"$PW\"}")" $B/api/login)" 200
curl -s -b $U $B/api/me > $T/me.json; python3 -c "import json;d=json.load(open('$T/me.json'));assert d['logged_in'] and d['plan']=='free' and d['daily_limit']==30 and d['trial_days_left']==7 and d['product_count']==30;print('PASS  /api/me：免费试用 7 天、每天 30 次、30 款产品')" || fail "/api/me" "$(cat $T/me.json)"
chk "登录后 /app 200" "$(curl -s -o /dev/null -w '%{http_code}' -b $U $B/app)" 200

curl -s -b $U -H "$J" -d '{"question":"中英人寿爱守护C款重大疾病保险的保障计划是什么？"}' $B/api/chat > $T/chat.json
python3 - "$T/chat.json" <<'PY' || echo "FAIL  问答"
import json,sys; d=json.load(open(sys.argv[1]))
assert d['ok'] and d['product']=='中英人寿爱守护C款重大疾病保险' and d['passages'], d
assert all(p['product'] in d['product'] for p in d['passages'])
print(f"PASS  问答：识别产品、{len(d['passages'])} 条出处段落、模式={d['mode']}、今日 {d['used_today']}/30")
PY
curl -s -b $U -H "$J" -d '{"name":"王女士","age":35,"slots":{"annual_income":50,"annual_expense":20,"retire_age":60,"life_cov":100,"annuity_paid":10,"ci_cov":30,"med_cov":0,"acc_cov":50}}' $B/api/advisor-gap > $T/gap.json
python3 - "$T/gap.json" <<'PY' || echo "FAIL  测算"
import json, os, sys
d = json.load(open(sys.argv[1]))
g = {k: v['gap'] for k, v in d['result']['items'].items()}
assert d['ok'] and g == {'life': 400, 'annuity': 340, 'ci': 150, 'medical': 200, 'accident': 450}, g
blob = json.dumps(d, ensure_ascii=False).lower()
terms = [part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip()]
assert all(part.lower() not in blob for part in terms)
print("PASS  测算：寿险400/年金340/重疾150/医疗200/意外450（与原算法样例一致），无禁用词")
PY
chk "测算缺必填项 400（不计次）" "$(curl -s -o /dev/null -w '%{http_code}' -b $U -H "$J" -d '{"age":35,"slots":{"annual_income":50}}' $B/api/advisor-gap)" 400
chk "普通用户 /admin 403" "$(curl -s -o /dev/null -w '%{http_code}' -b $U $B/admin)" 403
chk "普通用户 管理数据 403" "$(curl -s -o /dev/null -w '%{http_code}' -b $U $B/api/admin/stats)" 403

# 用掉剩余次数：已用 2 次，再调 28 次到 30
for i in $(seq 3 30); do curl -s -o /dev/null -b $U -H "$J" -d '{"question":"中意一生容安重大疾病保险的等待期是多久？"}' $B/api/chat; done
chk "第 30 次后 used_today=30" "$(curl -s -b $U $B/api/me | python3 -c 'import json,sys;print(json.load(sys.stdin)["used_today"])')" 30
code=$(curl -s -o $T/31.json -w '%{http_code}' -b $U -H "$J" -d '{"question":"中意一生容安重大疾病保险的等待期是多久？"}' $B/api/chat)
chk "第 31 次问答被拦 429" "$code" 429; echo "      提示：$(python3 -c "import json;print(json.load(open('$T/31.json'))['message'])")"
chk "第 31 次测算也被拦 429" "$(curl -s -o /dev/null -w '%{http_code}' -b $U -H "$J" -d '{"age":35,"slots":{"annual_income":50,"annual_expense":20,"retire_age":60}}' $B/api/advisor-gap)" 429

chk "管理员注册 200" "$(curl -s -o /dev/null -w '%{http_code}' -c $A -b $A -H "$J" -d "$(cap "{\"email\":\"admin@test.local\",\"password\":\"$APW\",\"consent\":true}")" $B/api/register)" 200
chk "管理员 /admin 200" "$(curl -s -o /dev/null -w '%{http_code}' -b $A $B/admin)" 200
curl -s -b $A "$B/api/admin/stats?range=all" > $T/stats.json
python3 - "$T/stats.json" "$E" <<'PY' || echo "FAIL  运营数据"
import json,sys; d=json.load(open(sys.argv[1])); e=sys.argv[2]
k=d['kpi']; names={p['name'] for p in d['pages']}
assert k['users']>=2 and k['paid']==0 and k['revenue']==0, k
assert {'首页介绍','定价区','条款 / 说明书问答','保障缺口测算'} <= names, names
masked=e[:2]+'***@'+e.split('@')[1]
row=[u for u in d['users'] if u['email']==masked][0]; assert row['used']==30, row
assert e not in json.dumps(d), 'email not masked'
print(f"PASS  运营页数据：注册 {k['users']}、今日访客 {k['visitors_today']}、付费 {k['paid']}、浏览项 {sorted(names)}；测试用户今日 {row['used']}/30，邮箱已打码")
PY
echo "（测试账号 $E，临时密码只存在本次脚本内存里）"
rm -rf $T
