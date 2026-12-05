#!/usr/bin/env python3
"""0o0o0o0.wang 的证书自动续期 / 自动部署。

子命令：
  status                看现有证书与到期天数（只读）
  apply                 申请一张新证书（免费 DV，DNS 自动验证）
  wait  <CertId>        等签发
  deploy<CertId>        部署到 COS 自定义域名（官方 SSL 接口，会先备份原绑定）
  verify                采样校验线上证书
  full                  一条龙：status → 需要则 apply → wait → deploy → verify
  rollback              回退到最近一次备份的证书

常用：
  ./scripts/renew-cert.py status
  ./scripts/renew-cert.py full --dry-run     # 只打印计划
  ./scripts/renew-cert.py full               # 剩余 < 30 天才真的续

凭据：环境变量 SECRET_ID / SECRET_KEY / COS_BUCKET / COS_REGION，
      或 ~/.config/tencent/0o0o0o0.ini（权限 600）。
依赖：python3 标准库 + curl。不装任何 SDK。
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

DOMAIN = os.environ.get("SITE_DOMAIN", "0o0o0o0.wang")
INI = os.path.expanduser(os.environ.get("TENCENT_CONF", "~/.config/tencent/0o0o0o0.ini"))
BACKUP_DIR = os.path.expanduser("~/.config/tencent/cert-backup")
SSL_HOST = "ssl.tencentcloudapi.com"
SSL_VER = "2019-12-05"


def log(msg=""):
    print(msg, flush=True)


def load_conf():
    conf = {}
    if os.path.exists(INI):
        with open(INI, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    conf[k.strip()] = v.strip()
    for k in ("SECRET_ID", "SECRET_KEY", "COS_BUCKET", "COS_REGION"):
        if os.environ.get(k):
            conf[k] = os.environ[k]
    missing = [k for k in ("SECRET_ID", "SECRET_KEY", "COS_BUCKET", "COS_REGION") if not conf.get(k)]
    if missing:
        sys.exit(f"✗ 缺少凭据: {', '.join(missing)}")
    return conf


def hmac256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def curl(args):
    r = subprocess.run(["curl", "-sS", "-m", "40", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout


# ---------------------------------------------------------------- 解析（绕开本机 fake-ip）
def doh_resolve(name):
    out = curl([f"https://dns.alidns.com/resolve?name={name}&type=A"])
    ans = (json.loads(out).get("Answer") or []) if out.strip().startswith("{") else []
    return [a["data"] for a in ans if a["type"] == 1]


def resolve_ips(host):
    ips = []
    try:
        ips = [ai[4][0] for ai in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]
    except OSError:
        pass
    ips = [ip for ip in ips if not (ip.startswith("198.18.") or ip.startswith("198.19.") or ip.startswith("127."))]
    return ips or doh_resolve(host)


# ---------------------------------------------------------------- 腾讯云 API（TC3 签名）
def tc3_call(c, service, host, action, payload, region=""):
    body = json.dumps(payload, separators=(",", ":"))
    ts = int(time.time())
    date = time.strftime("%Y-%m-%d", time.gmtime(ts))
    ct = "application/json; charset=utf-8"
    ch = f"content-type:{ct}\nhost:{host}\nx-tc-action:{action.lower()}\n"
    sh = "content-type;host;x-tc-action"
    creq = "\n".join(["POST", "/", "", ch, sh, hashlib.sha256(body.encode()).hexdigest()])
    scope = f"{date}/{service}/tc3_request"
    sts = "\n".join(["TC3-HMAC-SHA256", str(ts), scope, hashlib.sha256(creq.encode()).hexdigest()])
    k = hmac256(("TC3" + c["SECRET_KEY"]).encode(), date)
    k = hmac256(k, service)
    k = hmac256(k, "tc3_request")
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    auth = f"TC3-HMAC-SHA256 Credential={c['SECRET_ID']}/{scope}, SignedHeaders={sh}, Signature={sig}"
    args = ["-H", f"Authorization: {auth}", "-H", f"Content-Type: {ct}", "-H", f"Host: {host}",
            "-H", f"X-TC-Action: {action}", "-H", f"X-TC-Timestamp: {ts}", "-H", f"X-TC-Version: {SSL_VER}"]
    if region:
        args += ["-H", f"X-TC-Region: {region}"]
    out = curl([*args, "-d", body, f"https://{host}/"])
    try:
        resp = json.loads(out, strict=False)["Response"]
    except Exception:
        sys.exit(f"✗ {action} 返回无法解析：{out[:300]}")
    if "Error" in resp:
        sys.exit(f"✗ {action} 失败：{resp['Error'].get('Code')} {resp['Error'].get('Message')}")
    return resp


# ---------------------------------------------------------------- COS 只读查询（COS 签名）
def cos_call(c, method, params):
    host = f"{c['COS_BUCKET']}.cos.{c['COS_REGION']}.myqcloud.com"
    ips = resolve_ips(host)
    if not ips:
        sys.exit(f"✗ 解析不到 {host}")
    now = int(time.time())
    kt = f"{now - 60};{now + 3600}"
    sk = hmac.new(c["SECRET_KEY"].encode(), kt.encode(), hashlib.sha1).hexdigest()
    q_keys = sorted(params)
    q_str = "&".join(f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(str(params[k]), safe='')}" for k in q_keys)
    q_list = ";".join(urllib.parse.quote(k, safe="") for k in q_keys)
    headers = {"host": host}
    h_keys = sorted(headers)
    h_str = "&".join(f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(headers[k], safe='')}" for k in h_keys)
    h_list = ";".join(urllib.parse.quote(k, safe="") for k in h_keys)
    hs = "\n".join([method.lower(), "/", q_str, h_str]) + "\n"
    sts = "sha1\n" + kt + "\n" + hashlib.sha1(hs.encode()).hexdigest() + "\n"
    sig = hmac.new(sk.encode(), sts.encode(), hashlib.sha1).hexdigest()
    auth = (f"q-sign-algorithm=sha1&q-ak={c['SECRET_ID']}&q-sign-time={kt}&q-key-time={kt}"
            f"&q-header-list={h_list}&q-url-param-list={q_list}&q-signature={sig}")
    url = f"https://{host}/?" + urllib.parse.urlencode(params)
    return curl(["--resolve", f"{host}:443:{ips[0]}", "-H", f"Host: {host}",
                 "-H", f"Authorization: {auth}", "-X", method.upper(), url])


# ---------------------------------------------------------------- 业务
def days_left(end_time):
    t = calendar.timegm(time.strptime(end_time, "%Y-%m-%d %H:%M:%S")) - 8 * 3600
    return int((t - time.time()) // 86400)


def list_certs(c):
    resp = tc3_call(c, "ssl", SSL_HOST, "DescribeCertificates", {"Limit": 100, "Offset": 0})
    return [x for x in (resp.get("Certificates") or []) if x.get("Domain") == DOMAIN]


def newest_valid(certs):
    pool = [x for x in certs if x.get("Status") == 1]
    return max(pool, key=lambda x: x.get("InsertTime", "")) if pool else None


def cmd_status(c):
    certs = list_certs(c)
    if not certs:
        log(f"没有找到 {DOMAIN} 的证书")
        return 1
    for x in sorted(certs, key=lambda i: i.get("InsertTime", ""), reverse=True):
        log(f"  {x['CertificateId']:<12} {x.get('StatusName','?'):<8} 到期 {x['CertEndTime']}  剩 {days_left(x['CertEndTime'])} 天")
    cur, _ = current_binding(c)
    log(f"COS 当前绑定：{cur}")
    return 0


def current_binding(c):
    xml = cos_call(c, "GET", {"domaincertificate": "", "domainname": DOMAIN})
    return ET.fromstring(xml).findtext("CertificateInfo/CertId"), xml


def cmd_apply(c):
    for x in list_certs(c):
        if x.get("Status") in (0, 4, 13):
            log(f"复用在途证书 {x['CertificateId']}（{x.get('StatusName')}）")
            return x["CertificateId"]
    resp = tc3_call(c, "ssl", SSL_HOST, "ApplyCertificate", {
        "DvAuthMethod": "DNS_AUTO", "DomainName": DOMAIN, "PackageType": "83", "Alias": "auto-renew",
    })
    log(f"已提交申请 CertificateId={resp['CertificateId']}（DNS 自动验证，通常 1–5 分钟）")
    return resp["CertificateId"]


def cmd_wait(c, cid, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = tc3_call(c, "ssl", SSL_HOST, "DescribeCertificateDetail", {"CertificateId": cid})
        log(f"  [{int(time.time()-t0):>3}s] {r.get('StatusName')}  到期 {r.get('CertEndTime')}")
        if r.get("Status") == 1:
            return r
        if r.get("Status") in (2, 3, 7, 10, 14):
            sys.exit(f"✗ 证书状态异常：{r.get('StatusName')}")
        time.sleep(20)
    sys.exit("✗ 等待签发超时（15 分钟），稍后重跑 wait 即可")


def deploy_to_cos(c, cid):
    inst = f"{c['COS_REGION']}|{c['COS_BUCKET']}|{DOMAIN}"
    return tc3_call(c, "ssl", SSL_HOST, "DeployCertificateInstance", {
        "CertificateId": cid, "InstanceIdList": [inst], "ResourceType": "cos",
    }, region=c["COS_REGION"])


def cmd_deploy(c, cid, dry=False, timeout=900):
    old, xml = current_binding(c)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, time.strftime("%Y%m%d-%H%M%S.xml"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    log(f"当前绑定 {old}，已备份到 {path}")
    if old == cid:
        log("已经是这张证书，无需重复部署")
        return 0
    if dry:
        log(f"[dry-run] 会把 {old} → {cid}")
        return 0

    resp = deploy_to_cos(c, cid)
    log(f"已提交部署 DeployRecordId={resp.get('DeployRecordId')}，等待 COS 回写绑定（最长 15 分钟）…")
    t0 = time.time()
    while time.time() - t0 < timeout:
        got, _ = current_binding(c)
        if got == cid:
            log(f"✓ 绑定已更新为 {got}")
            log("  注意：边缘节点分发还要几分钟到半小时，期间不同节点可能各拿一个证书，属正常")
            return 0
        log(f"  [{int(time.time()-t0):>3}s] 绑定仍是 {got}")
        time.sleep(30)
    log("⚠ 绑定回写超时；可 `rollback` 回退，或去控制台手动绑定")
    return 1


def cmd_verify(c, samples=4):
    ips = resolve_ips(DOMAIN)
    if not ips:
        log("✗ 解析不到域名")
        return 1
    ip = ips[0]
    code = curl(["--resolve", f"{DOMAIN}:443:{ip}", "-sS", "-o", "/dev/null",
                 "-w", "%{http_code}", f"https://{DOMAIN}/"])
    seen = {}
    for _ in range(samples):
        out = subprocess.run(
            ["bash", "-c",
             f"echo | openssl s_client -connect {ip}:443 -servername {DOMAIN} 2>/dev/null "
             f"| openssl x509 -noout -enddate"],
            capture_output=True, text=True).stdout.strip()
        end = out.split("=")[-1]
        seen[end] = seen.get(end, 0) + 1
        time.sleep(2)
    log(f"首页 HTTP {code}")
    for end, n in seen.items():
        log(f"  TLS 证书到期 {end}  ×{n}")
    return 0 if code == "200" else 1


def cmd_full(c, threshold=30, dry=False):
    certs = list_certs(c)
    cur = newest_valid(certs)
    if cur:
        left = days_left(cur["CertEndTime"])
        log(f"当前证书 {cur['CertificateId']} 剩 {left} 天（阈值 {threshold} 天）")
        if left > threshold:
            log("还没到续期窗口，什么都不做。")
            return 0
        if dry:
            log(f"[dry-run] 会申请新证书并替换 {cur['CertificateId']}")
            return 0
    cid = cmd_apply(c)
    r = cmd_wait(c, cid)
    log(f"新证书 {r['CertificateId']} 到期 {r['CertEndTime']}")
    rc = cmd_deploy(c, cid, dry=dry)
    if rc == 0 and not dry:
        log("--- 线上采样 ---")
        cmd_verify(c)
    return rc


def cmd_rollback(c):
    files = sorted(os.listdir(BACKUP_DIR)) if os.path.isdir(BACKUP_DIR) else []
    if not files:
        sys.exit("没有备份可回滚")
    path = os.path.join(BACKUP_DIR, files[-1])
    old = ET.parse(path).getroot().findtext("CertificateInfo/CertId")
    resp = deploy_to_cos(c, old)
    log(f"已提交回滚到 {old}（DeployRecordId={resp.get('DeployRecordId')}，来自 {path}）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="0o0o0o0.wang 证书续期")
    ap.add_argument("cmd", choices=["status", "apply", "wait", "deploy", "verify", "full", "rollback"])
    ap.add_argument("cert_id", nargs="?")
    ap.add_argument("--threshold", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    c = load_conf()
    if a.cmd == "status":
        return cmd_status(c)
    if a.cmd == "apply":
        cmd_apply(c)
        return 0
    if a.cmd == "wait":
        cmd_wait(c, a.cert_id or sys.exit("需要 CertId"))
        return 0
    if a.cmd == "deploy":
        return cmd_deploy(c, a.cert_id or sys.exit("需要 CertId"), dry=a.dry_run)
    if a.cmd == "verify":
        return cmd_verify(c)
    if a.cmd == "rollback":
        return cmd_rollback(c)
    return cmd_full(c, threshold=a.threshold, dry=a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
