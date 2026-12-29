---
title: "Hugo + GitHub Pages 自动部署记录"
date: 2026-12-29T11:00:00+08:00
draft: false
description: "记录公开仓库、Hugo Actions 部署和 Giscus 评论的配置要点。"
summary: "把博客部署流程拆成构建、发布、评论和统计四部分，方便以后迁移或排错。"
tags: ["Hugo", "GitHub Actions", "GitHub Pages"]
categories: ["技术"]
ShowToc: true
---

## 部署流程

博客仓库是公开仓库，主分支为 `main`。发布流程如下：

1. Actions 检出代码和 PaperMod 主题子模块
2. 安装固定版本的 Hugo Extended
3. 执行 `hugo --minify` 生成 `public/`
4. 上传 Pages Artifact
5. 由 GitHub Pages 官方部署 Action 发布

Pages 的 Source 使用 **GitHub Actions**，而不是从分支直接读取，这样构建过程可控，也不需要在仓库里提交生成后的 HTML。

## 评论系统

Giscus 使用仓库的 Discussions 作为评论存储：

- Discussion 分类：`General`
- 映射方式：文章路径 `pathname`
- 语言：`zh-CN`
- 主题跟随浏览器

首次使用需要在 GitHub 上安装 Giscus App，并授权 `luwei571/blog` 仓库。

## 访问统计

Cloudflare Web Analytics 只需要在页面 `<head>` 中加入 beacon 脚本和站点 token。token 会在构建时写入页面，这是 Cloudflare Web Analytics 的正常用法；它不提供 IP 和 UV，只提供 PV、Visits、来源、国家、设备、浏览器等 RUM 聚合指标。

## 后续扩展

- 需要自定义域名时，在 Pages 设置中绑定域名，并同步修改 `hugo.toml` 的 `baseURL`
- 需要草稿私有、成品公开时，可以拆成私有写作仓库和公开发布仓库
- 图片建议压缩后放在 `static/images/`，或者使用独立图床
