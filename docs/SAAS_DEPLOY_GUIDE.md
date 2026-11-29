# Claim Arbiter · SaaS 一键上线部署实战指南 (Turnkey SaaS Guide)

本指南提供将 **Claim Arbiter (多智能体可信研判与证据溯源云平台)** 完整上线发布为商业化 SaaS 的具体落地操作。

---

## 整体架构与分工

| 模块 | 部署平台 | 作用 | 配置文件/目录 |
|---|---|---|---|
| **SaaS 前端 Web 应用** | **Vercel** | 用户登录注册、提交核查、实时流式查看辩论流程与证据溯源看板、Stripe 订阅 | `saas-web/` |
| **云端数据库与任务中枢** | **Supabase** | 用户多租户管理、任务队列 (`tasks`)、证据库 (`evidence_items`)、实时推送 | `supabase/schema.sql` |
| **异步多智能体计算节点** | **Render / VPS** | 常驻后台 Worker，从 Supabase 接单并执行 9 角色辩论、四级仲裁消解与哈希封存 | `duozhi/saas_worker.py` |

---

## 第一步：在 Supabase 初始化数据库表结构

1. 打开 [Supabase 控制台](https://supabase.com/dashboard) 创建或进入你的项目。
2. 进入左侧 **SQL Editor** -> 点击 **New query**。
3. 打开本地的 [`supabase/schema.sql`](file:///d:/projects/claim-arbiter/supabase/schema.sql)，将内容全选复制并粘贴到 Supabase SQL 编辑器中。
4. 点击 **Run** 执行：
   - 自动创建 `profiles`（含每人免费 10 次核查点数）、`projects`、`tasks`、`evidence_items` 表。
   - 自动启用 RLS 行级权限隔离与 Realtime 实时数据流通道。
5. 进入 Supabase 左侧 **Project Settings -> API**，记录下：
   - `Project URL`
   - `anon public key`
   - `service_role secret key`（千万保密，仅给后端 Worker 使用）

---

## 第二步：将前端 Web 应用部署到 Vercel

1. 打开 [Vercel Dashboard](https://vercel.com/dashboard) -> 点击 **Add New... -> Project**。
2. 导入你的 GitHub 仓库 `claim-arbiter`。
3. 在部署配置中进行如下设置：
   - **Root Directory**：点击 Edit，选择 **`saas-web`**（极其关键，前端在该子目录）。
   - **Framework Preset**：`Vite`（Vercel 会自动识别）。
   - **Environment Variables** 添加两项：
     - `VITE_SUPABASE_URL` = 你的 Supabase Project URL
     - `VITE_SUPABASE_ANON_KEY` = 你的 Supabase anon key
4. 点击 **Deploy**，大约 40 秒后即可完成构建，获得类似 `https://claim-arbiter-app.vercel.app` 的全球专属公网域名！

---

## 第三步：将后台 Worker 部署到 Render（异步接单计算）

后台 Worker 会 24 小时监听 Supabase 中的 `tasks` 表，一旦有用户在 Vercel 前端点击“发起研判”，Worker 立即接单并执行多智能体辩论。

1. 打开 [Render Dashboard](https://dashboard.render.com/)。
2. 点击 **New + -> Background Worker**（或继续用现有的 Web Service 也可以）。
3. 关联你的 GitHub 仓库 `claim-arbiter`，设置如下：
   - **Runtime**：`Python 3`（或 Docker 均可）
   - **Build Command**：`pip install -r requirements.txt`
   - **Start Command**：`python -m duozhi.saas_worker`
   - **Environment Variables**：
     - `SUPABASE_URL` = 你的 Supabase Project URL
     - `SUPABASE_SERVICE_ROLE_KEY` = 你的 Supabase `service_role` 密钥
     - `DUOZHI_LLM_API_KEY` = 你的大模型 API 密钥（如 OpenAI / DeepSeek / 通义千问）
     - `DUOZHI_LLM_BASE_URL` = 你的中转地址或官方网关
4. 点击 **Create Background Worker** 开始运行。

---

## 第四步：本地一键体验与测试

在部署到云端前，你可以直接在本地电脑上秒级预览体验前端：

```powershell
# 1. 启动本地前端开发服务器
cd d:\projects\claim-arbiter\saas-web
npm run dev
```

浏览器打开 `http://localhost:5173`，即可看到：
- **中英双语一键切换**。
- **预置实测基准案例**（刘翔编制争议、柬泰边境冲突、科技公司财报造假审计）。
- **9 角色对抗式辩论流水线实时进度**。
- **双栏式证据溯源库**（支撑事实 vs 冲突事实高亮对比）。
- **SHA-256 不可篡改哈希审计指纹**。
- **一键导出 Markdown / PDF 证据卷宗**。
