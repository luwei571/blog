# 看哪这人

个人博客，技术栈：

- **Hugo Extended 0.157.0**：静态站点生成
- **PaperMod v8.0**：主题
- **GitHub Actions + GitHub Pages**：自动构建并部署
- **Pages CMS**：网页端可视化内容后台
- **Cloudflare Web Analytics**：访问统计（RUM）
- **Giscus**：评论区，基于公开仓库 Discussions

线上地址：https://blog.sceau.de/

## 仓库说明

- 本仓库 `luwei571/blog` 为**公开仓库**，所有文章、图片和配置都会公开，请勿提交密码、Token、API Key 或其他敏感信息。
- 公开文章放在 `content/posts/`，地址为 `/posts/<文件名>/`。
- 图片放在 `static/images/`，通过 Pages CMS 上传后引用到文章正文。
- 未完成的草稿可以使用 `draft: true`，Hugo 构建时会跳过；但草稿源文件仍在公开仓库里，不适合存放敏感内容。

## 写文章

### 用 Pages CMS（推荐）

打开 https://app.pagescms.org/ ，用 GitHub 账号 `luwei571` 登录并选择 `luwei571/blog` 仓库。侧边栏包括：

- **文章**：`content/posts/*.md`
- **关于页面**：`content/about.md`
- **图片**：上传到 `static/images/`
- **重新构建并发布**：手动触发 `.github/workflows/hugo.yml`

说明：

- 新建文章不用手写文件名，Pages CMS 自动用 `{primary}.md`（标题生成的 slug）创建文件；中文标题会生成中文文件名，网址也会带中文，想要英文网址可以把标题写成英文或创建后重命名文件。
- 新文章默认 `draft: false`，点保存即提交到 `main` 并触发 Actions 自动部署；想先存草稿，打开文章里的「草稿（不发布）」开关再保存。
- 发布时间使用 `yyyy-MM-dd'T'HH:mm:ssXXX` 格式（自动带 `+08:00`）；Hugo 会忽略晚于当前时间的未来文章。

### 本地 Markdown

在 `content/posts/` 新建 Markdown，推送到 `main` 后由 Actions 自动部署。安装 Hugo Extended `0.157.0` 后可本地预览：

```powershell
hugo server -D
```

## 部署与域名

- 托管：GitHub Pages，仓库 Settings → Pages → Source 选择 **GitHub Actions**。
- 工作流 `.github/workflows/hugo.yml`：检出仓库（含 PaperMod 子模块）→ 安装 Hugo Extended 0.157.0 → 配置并构建 → 上传 Pages artifact → 部署到 GitHub Pages。
- 自定义域名：`blog.sceau.de`；DNS 中 `blog` 的 CNAME 指向 `luwei571.github.io`。
- 仓库不需要 Cloudflare API Token；Cloudflare Web Analytics 使用公开的浏览器 beacon token。

## 每日自动更新栏目

站点包含 `/daily/` 聚合入口和四个自动更新栏目：

- `/daily/wallpaper/`：每日壁纸（Wikimedia Commons、NASA APOD；Bing 仅外链）
- `/daily/video/`：每日视频（Wikimedia Commons Media of the Day；纯音频日自动跳过，视频不下载入库，页面使用外链播放）
- `/daily/today/`：历史上的今天（Wikimedia Feed API）
- `/daily/releases/`：开源项目更新追踪（GitHub Releases API / Atom Feed）
- `/daily/markets/`：天气、空气质量、人民币汇率与加密货币行情

实现方式：

- `scripts/daily/run_all.py`：抓取并生成每日 Markdown；单个数据源失败不影响其他栏目。
- `config/daily/releases.json`：追踪的开源仓库列表。
- `config/daily/markets.json`：天气城市、汇率目标与加密货币配置。
- `content/daily/`、`data/daily/`、`static/daily/`：生成的文章、状态与壁纸图片。
- `.github/workflows/hugo.yml`：每天 UTC 00:00（北京时间 08:00）自动抓取、提交、构建并部署；也支持手动触发并传入 `date`、`only`、`force` 参数补跑。
- 历史回填：`python3 scripts/daily/backfill.py --days 7`（或在 Actions 手动触发时填写 `backfill` 天数）。历史行情使用 Open-Meteo Archive、Frankfurter 历史日期、CoinGecko 历史价格；历史版本更新按 GitHub Releases 的发布日期归档。
- 注意：`content/daily/` 与 `data/daily/state/` 由脚本维护，不建议手工编辑；每日文章不进入搜索索引。

## 配置说明

- `hugo.toml`：站点标题、菜单、PaperMod 参数、`baseURL`、Giscus、Cloudflare Web Analytics token。
- `.pages.yml`：Pages CMS 内容模型（文章 / 关于页 / 图片库 / 重新构建按钮）。
- `.github/workflows/hugo.yml`：构建并部署到 GitHub Pages（支持手动触发，含 Pages CMS 的 payload 输入）。
- `layouts/partials/comments.html`：Giscus 评论区模板。
- `layouts/partials/extend_head.html`：Cloudflare Web Analytics beacon。

### Cloudflare Web Analytics

`hugo.toml` 的 `params.cloudflareAnalyticsToken` 为 `blog.sceau.de` 的公开浏览器 beacon token（不是 API Token）；Cloudflare 账号下 Web Analytics 站点 `blog.sceau.de` 已创建。