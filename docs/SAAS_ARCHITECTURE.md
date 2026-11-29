# Claim Arbiter · 企业级 SaaS 架构蓝图 (Enterprise SaaS Blueprint)

`claim-arbiter` 具备**九角色流水线、四级仲裁消解、证据链段落级可溯源与哈希链防篡改审计**等硬核能力。将它从当前的单机/竞赛操作台升级为商业化 **B2B / Multi-Tenant SaaS**，可构建高壁垒的“**AI 可信研判与事实核查基础设施**”。

---

## 1. 核心商业定位与目标客群

| 产品形态 | 目标客户 | 解决痛点 | 商业化模式 |
|---|---|---|---|
| **Fact-Checking & Provenance API** | AI 开发者、大模型应用企业 | LLM 幻觉生成、报告不可靠、缺乏原始依据 | 按调用量计费 (Pay-as-you-go) |
| **合规与研判审查工作台 (Workbench SaaS)** | 律所、金融投资机构、监管合规团队 | 合同漏洞比对、财报/造假交叉求证、多信源矛盾裁决 | 按席位订阅 ($99~$499/席位/月) |
| **私有化证据仲裁中台 (Enterprise)** | 政企内网、军工、医疗科研机构 | 封闭涉密语料研判、全过程合规不可篡改审计 | 专属授权费 + 定制实施服务 |

---

## 2. SaaS 整体技术架构图

```
                ┌──────────────────────────────────────────────┐
                │        Client Layer (Web / API / MCP)        │
                │  - React/Vue SaaS Workbench (Multi-Language) │
                │  - Python / TypeScript SDK                   │
                │  - MCP Server (Claude, Cursor, Copilot)      │
                └──────────────────────┬───────────────────────┘
                                       │ HTTPS / WSS
                ┌──────────────────────▼───────────────────────┐
                │           API Gateway & Auth Layer           │
                │  - Reverse Proxy (Kong / Envoy / Cloudflare) │
                │  - Multi-Tenant Auth (Clerk / Supabase / JWT)│
                │  - Rate Limiter & Token Quota Metering       │
                └──────────────────────┬───────────────────────┘
                                       │
        ┌──────────────────────────────┼──────────────────────────────┐
        ▼                              ▼                              ▼
┌───────────────┐              ┌───────────────┐              ┌───────────────┐
│ Tenant API    │              │ Task Dispatch │              │ Billing Engine│
│ - Projects    │              │ - Celery / RQ │              │ - Stripe Webhk│
│ - Corpus Upload│              │ - Job Queue   │              │ - Credit Meter│
│ - Audit Query │              │ - WebSocket   │              │ - Usage Limits│
└───────┬───────┘              └───────┬───────┘              └───────┬───────┘
        │                              │                              │
        │                              ▼                              │
        │              ┌──────────────────────────────┐               │
        │              │   Multi-Agent Worker Pool    │               │
        │              │  (duozhi Core Orchestration) │               │
        │              │  - Parser -> Screener        │               │
        │              │  - Extractor -> Advocate     │               │
        │              │  - Checker -> Arbiter        │               │
        │              │  - Reviewer -> Hash Audit    │               │
        │              └───────────────┬──────────────┘               │
        │                              │                              │
        ▼                              ▼                              ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                             Storage Layer                                   │
│  - PostgreSQL: Multi-Tenant Metadata, User Profiles, Tasks, Conclusions     │
│  - Object Storage (AWS S3 / OSS): Raw Documents Corpus, Intermediate JSONs  │
│  - Redis: Job Queue, Progress State, Short-lived Memory & Rate Limits       │
│  - Hash Chain Ledger: Append-only Immutable Audit Logs (`audit.jsonl`)      │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. 多租户数据模型设计 (PostgreSQL Schema)

```sql
-- 1. 租户组织与用户
CREATE TABLE organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    plan_tier VARCHAR(50) DEFAULT 'free', -- free, pro, enterprise
    stripe_customer_id VARCHAR(100),
    credits_remaining INT DEFAULT 100,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id UUID REFERENCES organizations(id) ON DELETE CASCADE,
    email VARCHAR(255) UNIQUE NOT NULL,
    role VARCHAR(50) DEFAULT 'member', -- owner, admin, member
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 2. 研判专题与语料集
CREATE TABLE topics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id UUID REFERENCES organizations(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    description TEXT,
    corpus_s3_url VARCHAR(512) NOT NULL, -- 指向 S3 中的 raw_documents.json
    doc_count INT DEFAULT 0,
    para_count INT DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 3. 研判任务与运行状态
CREATE TABLE adjudication_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id UUID REFERENCES organizations(id) ON DELETE CASCADE,
    topic_id UUID REFERENCES topics(id) ON DELETE CASCADE,
    mode VARCHAR(50) DEFAULT 'multi', -- multi (多智能体) / single (单基线)
    status VARCHAR(50) DEFAULT 'pending', -- pending, running, completed, failed
    model_config JSONB NOT NULL,
    progress INT DEFAULT 0, -- 0-100%
    llm_call_stats JSONB,
    total_tokens INT DEFAULT 0,
    estimated_cost_cents INT DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    completed_at TIMESTAMP WITH TIME ZONE
);

-- 4. 结论与段落级溯源证据
CREATE TABLE adjudication_conclusions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID REFERENCES adjudication_jobs(id) ON DELETE CASCADE,
    question_id VARCHAR(50) NOT NULL,
    question_text TEXT NOT NULL,
    conclusion TEXT NOT NULL,
    confidence_score NUMERIC(5, 4), -- 0.0000 ~ 1.0000
    confidence_formula TEXT,
    decisions JSONB,
    causal_chains JSONB,
    supporting_evidence JSONB,
    conflicting_evidence JSONB,
    audit_chain_head VARCHAR(64) -- 关联的哈希链最新头哈希
);
```

---

## 4. 标准 RESTful API 规范

外部开发者或前端通过标准 RESTful 接口驱动后台多智能体流水线：

### 1. 提交新研判任务
- **Endpoint**: `POST /api/v1/adjudications`
- **Request Body**:
```json
{
  "topic_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "mode": "multi",
  "questions": [
    {
      "question_id": "q_001",
      "question": "公司是否在2024年第一季度完成了对目标资产的并表审计？"
    }
  ],
  "llm_options": {
    "arbiter_model": "deepseek-reasoner",
    "use_cache": true
  }
}
```
- **Response**: `202 Accepted`，返回 `{"job_id": "..."}`。

### 2. 实时订阅流水线进度 (SSE / WebSocket)
- **Endpoint**: `GET /api/v1/adjudications/{job_id}/stream`
- 实时推送各角色（Parser、Screener、Extractor、Advocate、Checker、Arbiter）的调用事件和中间推理。

### 3. 获取段落级证据溯源报告
- **Endpoint**: `GET /api/v1/adjudications/{job_id}/provenance`
- 返回带原始引用段落、字符级偏移（`char_start`, `char_end`）、同源簇 ID 和哈希链校验状态的完整报告。

---

## 5. 商业变现与定价阶梯 (Pricing Model)

- **Developer (免费体验)**：
  - 每月免费 3 次完整多智能体研判
  - 基础模型支持
  - 社区支持
- **Pro ($99 / 月 / 席位)**：
  - 每月 150 次深度研判任务
  - 自选顶级推理大模型（DeepSeek R1、Claude 3.5 Sonnet、GPT-4o）
  - 导出不可篡改哈希链审计报表与可视化面板
  - 标准 REST API & MCP 插件调用
- **Enterprise (按需定制)**：
  - 私有化隔离部署（VPC / 本地私网）
  - 接入企业专属知识库/数据湖
  - 99.9% SLA 保证与定制审核策略
