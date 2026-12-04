# 0o0o0o0.wang

一个单页名片，用来让域名「活着」—— 顺带保住 ICP 备案。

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

### 一次性配置（控制台，约 5 分钟）

1. **建桶**：COS → 创建存储桶，地域选**广州**（和原站同域），访问权限「公有读私有写」。
2. **开静态网站**：桶 → 基础配置 → 静态网站 → 开启，索引文档 `index.html`，错误文档 `404.html`。
3. **绑域名**：桶 → 域名与传输管理 → 自定义 CDN 加速域名 → 填 `0o0o0o0.wang`（要有有效备案才会通过）。
4. **上证书**：腾讯云 SSL 申请免费证书 → 部署到 CDN。
5. **改解析**：DNSPod 里把 `0o0o0o0.wang` 的 A 记录（现在是 `106.52.110.138`）改成 CNAME，
   指向控制台给的那个 CDN 域名。

> 也可以直接用「静态网站」源站形式的默认域名先验证内容，再绑自定义域名。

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

## 备案维护清单

- [ ] 页脚备案号换成真实的，并链接到 `https://beian.miit.gov.cn/`
- [ ] 网站开通 30 日内办理**公安联网备案**（`beian.mps.gov.cn`），拿到编号后加到页脚
- [ ] 域名解析始终指向境内（不要挂 Cloudflare 橙云 / Vercel / 任何境外 CDN）
- [ ] 换云厂商要在新接入商处做**接入备案**，别让站点空着
- [ ] 个人备案不做经营性内容（收费、广告、电商都不行）

## 待办

- [ ] `public/index.html` 里的备案号占位符 `粤ICP备XXXXXXXX号-1`
- [ ] 自我介绍那句可以再改准确点
- [ ] 博客上线后，把「筹备中」那个链接换成真地址
