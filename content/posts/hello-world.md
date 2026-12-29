---
title: "博客上线：从 GitHub Pages 开始"
date: 2026-12-29T10:00:00+08:00
draft: false
description: "用 Hugo、GitHub Actions 和 GitHub Pages 搭一个零服务器的个人博客。"
summary: "记录这个博客的搭建方式：公开仓库、Hugo 静态生成、Actions 自动部署、Giscus 评论和 Cloudflare Web Analytics。"
tags: ["Hugo", "GitHub Pages", "博客"]
categories: ["技术"]
ShowToc: true
---

这个博客终于上线了。整套方案只使用 GitHub 免费资源，不需要买服务器，也不需要维护后端：

- **Hugo**：把 Markdown 生成静态 HTML，构建速度快，单个二进制即可运行
- **GitHub Actions**：每次推送自动构建并发布
- **GitHub Pages**：托管生成的静态站点
- **Giscus**：基于 GitHub Discussions 的评论系统，不需要数据库
- **Cloudflare Web Analytics**：轻量的访问统计，不依赖 Cookie

## 为什么选 Hugo

相比带运行时依赖的博客系统，Hugo 的维护成本很低。文章就是仓库里的 Markdown 文件，改完推送，Actions 自动更新站点。

## 写文章

在 `content/posts/` 下新建一个 Markdown 文件：

```markdown
---
title: "文章标题"
date: 2026-12-29T10:00:00+08:00
draft: false
tags: ["标签"]
---

正文内容。
```

提交并推送到 `main` 分支后，GitHub Actions 会自动完成构建和发布。

## 评论与统计

文章底部的评论区由 Giscus 提供，评论会保存在本仓库的 Discussions 里。访问统计使用 Cloudflare Web Analytics，页面里只加载一个轻量 beacon 脚本。

欢迎在下方留言，或者到 GitHub 仓库交流。
