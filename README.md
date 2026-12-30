# 片刻 PIANKE

一个只陈列图片与影像的静态站点，使用 **Hugo + GitHub Actions + GitHub Pages + Cloudflare Web Analytics** 构建，不需要常驻服务器或数据库。

线上地址：https://blog.sceau.de/

## 站点结构

- **首页** `/`：今日精选、今日图片/视频、最新影像、主题合集入口。
- **图片** `/images/`：全部图片，支持按自然、动物、植物、艺术、城市、建筑、太空筛选；图片详情位于 `/daily/wallpaper/<date>/`。
- **视频** `/videos/`：全部视频；视频详情位于 `/daily/video/<date>/`，普通视频使用外链直链，YouTube 来源使用嵌入播放。
- **合集** `/collections/`：按自然与生灵、城市与建筑、艺术与人文、太空与宇宙、影与动编排。
- **每日** `/daily/`：最新图片与视频，以及全部影像时间线。
- **关于** `/about/`：站点说明、来源与许可说明。
- **旧博客归档** `/posts/`：早期文字文章保留归档；原文字型每日栏目（历史上的今天、开源追踪、行情）已停用并从内容目录移除。

## 设计规范

- 画布 `#FBFCFD`，次级面 `#F4F7FA`，卡片 `#FFFFFF`
- 主文字 `#101828`，次文字 `#667085`，发丝边 `#E4E9F0`
- 唯一强调色：低饱和钢蓝 `#3F6AD8`
- 圆角 14–16px，轻阴影；页面任何列表、筛选和代码块都不设置内部滚动条
- Logo：`layouts/partials/logo.html`，静态图标：`static/logo.svg`、`static/favicon.svg`

## 每日影像更新

- **每日壁纸** `/daily/wallpaper/`：每日抓取 NASA APOD、NASA Earth Observatory、ESA/Hubble、ESO Picture of the Week；按星期轮换抓取 The Met Open Access、Art Institute of Chicago、Cleveland Museum of Art、Smithsonian Open Access、Europeana、Openverse、Library of Congress、NYPL Digital Collections，以及 Wikimedia Commons 的动物、植物、城市、建筑精选分类。原有的 Wikimedia Commons POTD / Bing 来源脚本保留，与多源脚本并存。
- **每日视频** `/daily/video/`：原有 Wikimedia Commons Media of the Day，加上 NASA Image and Video Library、Internet Archive Movies、YouTube 频道 RSS（默认 NASA 频道，配置在 `config/daily/media.json`）。

实现方式：

- `scripts/daily/run_all.py`：抓取当日图片与视频，生成 Markdown 和元数据；单个来源失败不影响其他内容。模块可选项：`wallpaper,images,video,videos`。
- `scripts/daily/fetch_images.py` / `scripts/daily/fetch_videos.py`：多来源图片与视频抓取脚本，按来源记录状态到 `data/daily/images_status.json`、`data/daily/videos_status.json`，去重记录写入 `data/daily/state/media_seen.json`。
- `scripts/daily/backfill.py`：补跑历史日期，`--end-date` 为排除端点。
- `content/daily/`：生成的 Markdown 内容，支持 `display_title`、`display_category`、`display_desc` 覆盖展示文案；缺省时模板会自动清理来源标题并推断分类。
- `data/daily/`、`static/daily/`：抓取状态、图片和视频封面。
- `.github/workflows/hugo.yml`：每 3 小时自动抓取、提交、构建并部署；也支持手动触发 `date`、`only`（`wallpaper,images,video,videos`）、`force`、`backfill`、`auto_backfill`。补抓历史区间用 `date` 作为结束日期（不含）并设置 `backfill` 天数，例如 `date=2026-02-01`、`backfill=31` 即补抓 2026 年 1 月整月。可选 Secrets：`SMITHSONIAN_API_KEY`、`EUROPEANA_API_KEY`、`NYPL_API_TOKEN`（NYPL 未设置时自动跳过）。
- `scripts/daily/auto_backfill.py`：2026 全年自动补抓脚本。每天最多执行 1 个月，按 1 月至 12 月顺序自动补抓并记录到 `data/daily/auto_backfill.json`；定时任务自动运行，不需要手动触发。新下载且超过 1 MB 的图片会自动压缩到最长边 1920px、JPEG 质量 82，避免 GitHub Pages 超过 1 GB；当 `static/daily` 超过 900 MB 时会自动暂停并在日志中说明。补抓失败的月份最多重试 2 次，仍缺日期的月份会记录为 `done_with_gaps` 后继续下一个月。手动立即补抓一轮可触发 `workflow_dispatch` 并勾选 `auto_backfill`。
- 旧文字栏目模板和相关内容已移除；`scripts/daily/` 中的 Wikimedia POTD / MOTD 旧抓取脚本与多源脚本并存，由 `run_all.py` 统一调度。

## 本地开发

需要 Hugo Extended `0.157.0`：

```powershell
hugo server -D
```

构建生产文件：

```powershell
hugo --gc --minify --baseURL "https://blog.sceau.de/"
```

## 仓库与部署

- 仓库 `luwei571/blog` 为**公开仓库**，所有图片、元数据和配置都会公开；请勿提交密码、Token、API Key 或其他敏感信息。
- 托管：GitHub Pages（Source 选择 **GitHub Actions**）。
- 工作流 `.github/workflows/hugo.yml`：检出仓库 → 抓取每日影像（定时/手动）→ 提交内容 → 安装 Hugo Extended 0.157.0 → 构建 → 上传 Pages artifact → 部署。
- 自定义域名 `blog.sceau.de` 的 DNS CNAME 指向 `luwei571.github.io`。
- Cloudflare Web Analytics 使用公开的浏览器 beacon token，配置在 `hugo.toml` 的 `params.cloudflareAnalyticsToken`。
- 评论区（Giscus）已按纯影像站方案移除。

## 主要文件

- `hugo.toml`：站点标题、描述、菜单、分页、Cloudflare Web Analytics token。
- `assets/css/site.css`：全站样式与响应式布局。
- `static/js/site.js`：移动端导航交互；图库筛选与分页由 Hugo 生成静态页面完成。
- `layouts/`：自定义页面模板、媒体卡片、详情页与品牌组件。
- `content/images/_index.md`、`content/videos/_index.md`、`content/collections/_index.md`：展示站入口页。
- `content/daily/wallpaper/`、`content/daily/video/`：每日媒体内容。
- `layouts/partials/media/meta.html`：统一整理标题、分类、描述、作者、许可与来源链接。