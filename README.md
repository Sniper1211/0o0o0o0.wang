# 0o0o0o0.wang

一个单页名片，用来让域名「活着」—— 顺带保住 ICP 备案。

## 上线状态

| 项 | 值 |
|---|---|
| 线上地址 | https://0o0o0o0.wang/ |
| 托管 | 腾讯云 COS · 存储桶 `0o0o0o0-1253802422`（广州，公有读私有写） |
| 域名 | 自定义源站域名 → 静态网站源站 → `0o0o0o0-1253802422.cos-website.ap-guangzhou.myqcloud.com` |
| 证书 | TrustAsia DV，到期 **2027-03-04**（免费证书 90 天，需手动续） |
| 验收 | `./scripts/verify-live.sh`（DNS / 证书 / 内容 / 404 / 跳转） |


- 纯静态：无构建步骤、无第三方依赖、无外部请求（境内访问快）
- 三个文件就够：`index.html` / `404.html` / `robots.txt` / `sitemap.xml`

## 结构

```
public/            部署根目录，只把这个目录推上去
  index.html       主页面（内联 CSS + 一段装饰脚本）
  404.html         错误页
  robots.txt
  sitemap.xml
scripts/
  deploy-cos.sh    幂等同步到腾讯云 COS（rclone）
  check-placeholders.sh  上线前拦截假备案号
.github/workflows/deploy-cos.yml  推 main 自动部署
vercel.json        备用路线的配置
```

## 本地预览

```bash
cd public && python3 -m http.server 4173
# 打开 http://127.0.0.1:4173
```

## 上线路线 A：腾讯云 COS（推荐，能保住备案）

**为什么不是 Vercel**：你的备案接入商是腾讯云，备案有效性取决于「域名解析到境内、且有内容可访问」。
站点挂到 Vercel 后，流量走境外，腾讯云的核查会把它当成空壳网站 → 取消接入 → 备案失效。
所以想保备案，就必须落在境内。

### 一次性配置

**照 [docs/腾讯云-COS-上线步骤.md](docs/腾讯云-COS-上线步骤.md) 做** —— 6 步，每步都写了入口链接、点什么、成功长什么样。

一句话版本：COS 建桶（广州、公有读私有写）→ 基础配置里开静态网站 → 传 4 个文件 →
域名与传输管理 → 自定义源站域名（**源站类型必须选「静态网站源站」**）→ 绑免费证书 →
DNSPod 删掉 A 记录、加 CNAME。

> 不是「CDN 加速域名」，也不能选「默认源站」—— 两者都会让首页 404。

### 之后每次更新

```bash
cp .env.example .env   # 填腾讯云子账号密钥（建议只授 COS 权限）
./scripts/deploy-cos.sh --dry-run   # 先看会改什么
./scripts/deploy-cos.sh
```

或者配好 4 个 GitHub Secret（`COS_SECRET_ID` / `COS_SECRET_KEY` / `COS_BUCKET` / `COS_REGION`），
以后 push 到 main 就自动同步。

## 上线路线 B：Vercel（快，但会把备案作废）

```bash
npx vercel --prod        # 首次会要求登录，项目里已有 vercel.json
```

10 分钟能上线，**但它和「保活」是反的**：页面活着，备案会慢慢掉。
只适合你想先看效果、或者本来就不在乎这个备案的情况。

## 证书续期（自动）

免费证书 90 天，到期不会自动续。这里有一套全自动链路：

```bash
./scripts/renew-cert.py status      # 看现有证书和剩余天数
./scripts/renew-cert.py full --dry-run
./scripts/renew-cert.py full        # 剩余 <30 天才真的续
./scripts/renew-cert.py verify      # 采样校验线上 TLS
./scripts/renew-cert.py rollback    # 出问题回退到上次备份
```

链路：`SSL ApplyCertificate(DNS_AUTO) → 等签发 → DeployCertificateInstance(ResourceType=cos) → 回读绑定 → 线上采样`
GitHub Actions 每周一自动跑一次（`.github/workflows/renew-cert.yml`），只读检查，到期前 30 天才会动手。

> 注意：COS 的证书绑定是**异步**的，控制台回写通常几分钟、边缘全量分发可能到 30 分钟。
> 这期间不同边缘节点可能各拿一个证书，属正常现象，旧证书在有效期内不会导致访问失败。

## 备案维护清单

- [ ] 页脚备案号换成真实的，并链接到 `https://beian.miit.gov.cn/`
- [ ] 网站开通 30 日内办理**公安联网备案**（`beian.mps.gov.cn`），拿到编号后加到页脚
- [ ] 域名解析始终指向境内（不要挂 Cloudflare 橙云 / Vercel / 任何境外 CDN）
- [ ] 换云厂商要在新接入商处做**接入备案**，别让站点空着
- [ ] 个人备案不做经营性内容（收费、广告、电商都不行）

## 待办

- [x] 备案号已填：`辽ICP备19018485号-1`
- [ ] 博客上线后，把「筹备中」那个链接换成真地址
- [ ] `www.0o0o0o0.wang` 还指着已停用的旧服务器 `106.52.110.138`，要么删记录要么改成 CNAME（证书已含 www）
- [x] 邮箱暂不使用：页面的 mailto 入口已移除（域名本来也没有 MX 记录）
- [ ] 公安联网备案（开通 30 日内）
