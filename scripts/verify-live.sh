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

# 本机 DNS 可能被代理劫持成 fake-ip，统一走 DoH
doh() { curl -sS -m 8 "https://dns.alidns.com/resolve?name=$1&type=A"; }

pick() { # pick <dns-json> <记录类型> [all]
  python3 -c "
import sys,json
t=int('$2')
a=json.load(sys.stdin).get('Answer') or []
v=[x['data'] for x in a if x['type']==t]
print('\n'.join(v) if '${3:-}'=='all' else (v[0] if v else ''))
" 2>/dev/null
}

echo "== $DOMAIN =="

# 1. CNAME
CNAME=$(doh "$DOMAIN" | pick - 5)
case "$CNAME" in
  *.myqcloud.com.) pass "DNS 指向 COS：$CNAME" ;;
  "") fail "DNS 没有 CNAME 记录" ;;
  *) fail "CNAME 指向异常：$CNAME" ;;
esac

# 沿着 CNAME 链拿到全部边缘 IP
IPS=(); H="$DOMAIN"
for _ in 1 2 3 4 5; do
  R=$(doh "$H")
  A=$(echo "$R" | pick - 1 all)
  if [ -n "$A" ]; then IPS+=($A); break; fi
  N=$(echo "$R" | pick - 5)
  [ -z "$N" ] && break
  H="${N%.}"
done
[ ${#IPS[@]} -eq 0 ] && { fail "解析不到 IP"; echo "结论：失败"; exit 1; }
pass "边缘 IP：${IPS[*]}"

# 2. 内容（内容检查用 -k，避免证书问题干扰"页面对不对"的判断）
CODE=$(curl -sS -k -m 20 -o /tmp/verify_page.html -w '%{http_code}' --resolve "$DOMAIN:443:${IPS[0]}" "https://$DOMAIN/" 2>/dev/null)
[ "$CODE" = "200" ] && pass "首页 HTTP 200" || fail "首页返回 $CODE"
if [ -f "$ROOT/public/index.html" ]; then
  L=$(shasum -a 256 "$ROOT/public/index.html" | cut -d' ' -f1)
  R=$(shasum -a 256 /tmp/verify_page.html 2>/dev/null | cut -d' ' -f1)
  [ "$L" = "$R" ] && pass "线上内容与仓库一致" || fail "线上内容与仓库不一致（忘了上传？）"
fi

# 3. 证书：每个 IP 都要对（COS 证书是分节点下发的，单点通过不代表全网通过）
BAD=""; TOT=0; OK=0
for IP in "${IPS[@]}"; do
  for _ in 1 2; do
    TOT=$((TOT+1))
    CN=$(echo | openssl s_client -connect "$IP:443" -servername "$DOMAIN" 2>/dev/null \
         | openssl x509 -noout -subject 2>/dev/null | sed -n 's/.*CN *= *//p')
    case "$CN" in *"$DOMAIN"*) OK=$((OK+1)) ;; *) BAD="$BAD $IP(${CN:-无响应})" ;; esac
  done
done
NOTAFTER=$(echo | openssl s_client -connect "${IPS[0]}:443" -servername "$DOMAIN" 2>/dev/null \
           | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
[ "$OK" = "$TOT" ] && pass "证书全节点一致（$OK/$TOT，到期 $NOTAFTER）" \
                   || fail "证书未全节点生效（$OK/$TOT），异常节点：$BAD"
if ! echo | openssl s_client -connect "${IPS[0]}:443" -servername "$DOMAIN" 2>/dev/null \
     | openssl x509 -noout -checkend $((60*86400)) >/dev/null 2>&1; then
  fail "证书 60 天内到期，该续了"
fi

# 4. 404 与跳转
C404=$(curl -sS -k -m 10 -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:${IPS[0]}" "https://$DOMAIN/__not_exist__" 2>/dev/null)
[ "$C404" = "404" ] && pass "404 页正常" || fail "错误页返回 $C404"
CRED=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:80:${IPS[0]}" "http://$DOMAIN/" 2>/dev/null)
case "$CRED" in 301|302) pass "http 跳转到 https（$CRED）" ;; *) fail "http 未跳转：$CRED" ;; esac

echo
[ "$FAIL" = 0 ] && echo "结论：全部通过" || echo "结论：有项目未通过"
exit "$FAIL"
