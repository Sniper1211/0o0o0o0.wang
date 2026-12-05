#!/usr/bin/env bash
# 线上验收：一条命令核对 DNS / 证书 / 内容 / 404 / 跳转。
# 用法：./scripts/verify-live.sh [域名]
# 退出码：0 = 全过；1 = 有项没过
set -uo pipefail

DOMAIN="${1:-0o0o0o0.wang}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAIL=0

pass() { printf "  ✅ %s\n" "$*"; }
fail() { printf "  ❌ %s\n" "$*"; FAIL=1; }

# --- 本机 DNS 可能被代理劫持成 fake-ip，统一走 DoH ---
doh() {
  curl -sS -m 8 "https://dns.alidns.com/resolve?name=$1&type=${2:-A}"
}

resolve_ip() {
  local h="$1" i r
  for i in 1 2 3 4 5; do
    r=$(doh "$h" A)
    local ip cn
    ip=$(echo "$r" | python3 -c "import sys,json;a=json.load(sys.stdin).get('Answer') or [];print(next((x['data'] for x in a if x['type']==1),''))" 2>/dev/null)
    cn=$(echo "$r" | python3 -c "import sys,json;a=json.load(sys.stdin).get('Answer') or [];print(next((x['data'] for x in a if x['type']==5),''))" 2>/dev/null)
    [ -n "$ip" ] && { echo "$ip"; return 0; }
    [ -z "$cn" ] && return 1
    h="${cn%.}"
  done
  return 1
}

echo "== $DOMAIN =="

# 1. CNAME
CNAME=$(doh "$DOMAIN" A | python3 -c "import sys,json;a=json.load(sys.stdin).get('Answer') or [];print(next((x['data'] for x in a if x['type']==5),''))" 2>/dev/null)
case "$CNAME" in
  *.myqcloud.com.) pass "DNS 指向 COS：$CNAME" ;;
  "") fail "DNS 没有 CNAME 记录" ;;
  *) fail "CNAME 指向异常：$CNAME" ;;
esac

IP=$(resolve_ip "$DOMAIN") || { fail "解析不到 IP"; echo "结论：失败"; exit 1; }
pass "边缘 IP：$IP"

# 2. HTTPS + 内容
CODE=$(curl -sS -k -m 20 -o /tmp/verify_page.html -w '%{http_code}' --resolve "$DOMAIN:443:$IP" "https://$DOMAIN/" 2>/dev/null)
[ "$CODE" = "200" ] && pass "首页 HTTP 200" || fail "首页返回 $CODE"

if [ -f "$ROOT/public/index.html" ]; then
  LOCAL=$(shasum -a 256 "$ROOT/public/index.html" | cut -d' ' -f1)
  REMOTE=$(shasum -a 256 /tmp/verify_page.html 2>/dev/null | cut -d' ' -f1)
  [ "$LOCAL" = "$REMOTE" ] && pass "线上内容与仓库一致" || fail "线上内容与 public/index.html 不一致"
fi

# 3. 证书（分节点下发，采样 6 次看是否稳定）
OK=0; SAMPLES=6; LAST_CN=""
for i in $(seq 1 $SAMPLES); do
  echo | openssl s_client -connect "$IP:443" -servername "$DOMAIN" 2>/dev/null > /tmp/verify_cert.pem
  LAST_CN=$(openssl x509 -in /tmp/verify_cert.pem -noout -subject 2>/dev/null | sed -n 's/.*CN *= *//p')
  case "$LAST_CN" in *"$DOMAIN"*) OK=$((OK+1)) ;; esac
done
NOTAFTER=$(openssl x509 -in /tmp/verify_cert.pem -noout -enddate 2>/dev/null | cut -d= -f2)
if [ "$OK" = "$SAMPLES" ]; then
  pass "证书稳定：CN=$DOMAIN（$SAMPLES/$SAMPLES，到期 $NOTAFTER）"
elif [ "$OK" = "0" ]; then
  fail "证书未生效：返回的是 ${LAST_CN:-未知}（去 COS 域名管理确认已绑定证书）"
else
  fail "证书下发不稳定：$OK/$SAMPLES 次正确（拿到的仍是 ${LAST_CN}）。等 30 分钟再验；仍不稳就解绑重绑一次"
fi
if ! openssl x509 -in /tmp/verify_cert.pem -noout -checkend $((30*86400)) >/dev/null 2>&1; then
  fail "证书 30 天内到期，该续了"
fi

# 4. 404 与跳转
C404=$(curl -sS -k -m 10 -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:$IP" "https://$DOMAIN/__not_exist__" 2>/dev/null)
[ "$C404" = "404" ] && pass "404 页正常" || fail "错误页返回 $C404"

CRED=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:80:$IP" "http://$DOMAIN/" 2>/dev/null)
case "$CRED" in 301|302) pass "http 跳转到 https（$CRED）" ;; *) fail "http 未跳转：$CRED" ;; esac

echo
[ "$FAIL" = 0 ] && echo "结论：全部通过" || echo "结论：有项目未通过"
exit "$FAIL"
