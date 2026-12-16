---
title: Claim Arbiter
emoji: ⚖️
colorFrom: indigo
colorTo: blue
sdk: gradio
app_file: app.py
pinned: false
---

# Claim Arbiter — Multi-Agent Evidence Verification & Provenance Engine

> **Excellence Award · 2026 Beijing Huairou AI for Science · OPC Innovation Challenge (TRS Track)**  
> **Live Demo:** [claim-arbiter.onrender.com](https://claim-arbiter.onrender.com/)  
> **Core Package:** `duozhi` (Python 3, Custom JSON-RPC 2.0 MCP, Multi-Provider LLM Routing, Deterministic Guardrails & Hash-Chain Audit Logs)

**Claim Arbiter** is a multi-agent verification engine that evaluates disputed claims strictly within a closed document corpus, producing paragraph-level verbatim evidence chains, calibrated confidence scores, conflict resolution (including minority views and reopen conditions), causal explanations, and tamper-evident audit logs.

Inspired by forum-style cross-examination (BettaFish), the entire pipeline, deterministic verifier, MCP server/client, and web console are built from scratch in Python.

### Team & Roles
- **Ruike Yuan** *(Engineering, Demo Console, Visualization & Audit)*: Offline/web live demo console, interactive 6-tab verification workbench, tamper-evident hash-chain/HMAC audit ledger, and deployment.
- **Zhijun Nian** *(Architecture & Verification Lead)*: 9-role verification pipeline, 4-level arbitration logic, and claim-scope alignment.
- **Zhipei Qin** *(Evaluation & Data)*: Corpus curation/annotation, controlled ablation benchmarks, and metric verification.

---

## Architecture & Pipeline

```text
Question Parsing → Paragraph Screening (per-claim relevance) → Structured Extraction → Source Clustering
  → Advocates (one per competing claim) → Fact-Checker → [3rd-Party Agents via MCP / HTTP] → Arbiter
  → Deterministic Numeric Cross-Check → Support/Conflict Mapping → Confidence / Resolution / Causal / Reasoning Graph

Every agent invocation and output artifact digest is appended to a tamper-evident hash-chain ledger (audit.jsonl).
```

### Key Engineering Highlights
- **Deterministic Guardrails (No Blind LLM Trust)**: Source clustering, confidence scoring formulas, and numeric cross-checks (`duozhi/deterministic.py`) run deterministically without LLM calls, ensuring reproducible metrics and catching numeric hallucinations before output.
- **Custom Zero-Dependency MCP (JSON-RPC 2.0)**: Built-in `stdio` Model Context Protocol client & server (`duozhi/mcp.py`, `duozhi/mcp_server.py`) using only the Python standard library — allows plugging in external auditor agents and exposing Claim Arbiter itself as an MCP tool.
- **Tamper-Evident Audit Trail**: Every LLM prompt/response call and output file digest is chained via SHA-256 / HMAC (`duozhi/audit.py`) and independently verifiable offline.
- **Multi-Provider LLM Router + Disk Cache**: Route each agent role independently across OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Zhipu, Qwen, Kimi, OpenRouter, local Ollama, or any OpenAI-compatible endpoint — with automatic JSON repair, retry/backoff, live token/cost telemetry, and disk caching so re-runs skip already-screened inputs.
- **Zero-Key Offline Test Suite**: Deterministic fake LLM (`duozhi/fake_llm.py`) powers full offline smoke tests (`unittest`) and linting (`ruff`) with zero API keys required.

---

## Project Structure

```text
claim-arbiter/
├── duozhi/                  Core Python package
│   ├── pipeline.py          End-to-end topic pipeline (parse → screen → extract → debate → verify → arbitrate → assemble)
│   ├── prompts.py           Role-specific system & task prompts
│   ├── llm.py               OpenAI-compatible client: per-role routing, JSON repair, retries, disk cache, hooks
│   ├── model_config.py      Per-agent provider/model configuration (used by web console)
│   ├── deterministic.py     Deterministic source clustering, confidence formulas & numeric cross-checks
│   ├── corpus.py            Corpus loader, paragraph chunking & BM25 retrieval
│   ├── audit.py             Tamper-evident SHA-256 hash-chain / HMAC audit ledger & verifier
│   ├── agents.py            3rd-party agent integration (MCP / HTTP) feeding opinions into arbitration
│   ├── mcp.py               Minimal stdlib-only MCP implementation (stdio, JSON-RPC 2.0)
│   ├── mcp_server.py        Exposes Claim Arbiter verification capabilities as an MCP server
│   ├── console.py           Interactive live demo web console
│   ├── viz.py               Single-file interactive HTML reasoning & evidence workbench generator
│   ├── run_all.py           Batch runner across topics
│   ├── fake_llm.py          Offline mock LLM for zero-key testing
│   ├── package.py           Submission packaging & schema/provenance self-checks
│   ├── web/                 Web console & interactive panel frontend assets
│   └── eval/                Evaluation harness (scoring, conclusion consistency, validity, recall)
├── tools/                   Sample revision tools & 3rd-party MCP agent demo (demo_agent_mcp.py)
├── tests/                   Offline smoke tests (no API key required)
├── docs/                    Schema reference, deployment guide & agent integration docs
├── agents.example.json      Sample 3rd-party agent registry (copy to agents.json to enable)
├── data/                    Sample benchmark datasets
├── app.py                   Gradio / Hugging Face Spaces entrypoint
└── Dockerfile, docker-compose.yml
```

---

## Quick Start

### 1. Install & Run via CLI

```bash
pip install -r requirements.txt

export DUOZHI_LLM_API_KEY=sk-...
export DUOZHI_LLM_BASE_URL=https://api.deepseek.com      # or any OpenAI-compatible endpoint
export DUOZHI_LLM_MODEL=deepseek-flash

python -m duozhi.run_all <dataset_dir> runs/v1           # Run all topics
python -m duozhi.run_all <dataset_dir> runs/v1 --screen topk  # Pre-filter with BM25 to reduce token cost
DUOZHI_LLM_FAKE=1 python -m duozhi.run_all <dataset_dir> runs/test  # Offline pipeline dry-run (no API key)
```

For single-topic execution:
```bash
python -m duozhi.pipeline <topic_dir> <output_dir> --questions questions.json
```

*(Windows users can copy `duozhi/env.local.example` to `.env.local`, fill in API keys, and use `console.bat` / `run.bat` / `pack.bat`.)*

### 2. Interactive Live Demo Console

```bash
python -m duozhi.console --port 8765
# Open http://127.0.0.1:8765 (use --host 0.0.0.0 for LAN access)
```

- Select benchmark topics or upload custom `raw_documents.json` + questions
- Toggle between **Multi-Agent Collaboration** and **Single-Agent Baseline**
- Inspect live agent workflow graphs, raw prompts/JSON outputs, per-question conclusions, confidence breakdown, cache hit rates, and real-time token/cost telemetry
- Configure per-agent LLM providers in the top-right **Model Config** modal (supports OpenAI, Claude, Gemini, DeepSeek, OpenRouter, Ollama, and custom OpenAI-compatible endpoints) with live connection tests

### 3. Tests & Linting (Zero API Keys Required)

```bash
python -m unittest discover tests
ruff check . && ruff format --check .
```

---

## MCP Integration & Tamper-Evident Audit

See [docs/智能体接入.md](docs/智能体接入.md) for protocol details.

```bash
cp agents.example.json agents.json          # Enable sample 3rd-party MCP auditor agent
python -m duozhi.mcp_server                 # Serve Claim Arbiter as an MCP tool over stdio
python -m duozhi.audit runs/<run>/<topic>   # Verify hash-chain integrity & output digests
```

---

## Interactive Reasoning Panel & Visualization

```bash
python -m duozhi.viz <dataset_root> <run_output_root>
# Generates <run_output_root>/panel.html (open directly in any browser)
```

Features a 6-tab drill-down workbench (`graph / ev / trace / res / causal / conf`):
- **Reasoning Graph**: Conclusion → scope group → claim verdict → evidence chain with conflict annotations and hover-highlighting
- **Verbatim Provenance**: Click any conclusion to drill straight into highlighted source paragraphs
- **Full Multi-Agent Trace**: Inspect every turn from Advocates, Fact-Checker, Arbiter, Evidence Selector, and Reviewer
- **Interactive Recalculation**: Adjust evidence weights, source tiers, verdicts, or conclusions in the browser and recalculate calibrated confidence scores live using the exact deterministic formula

---

## Evaluation Harness & Outputs

```bash
python -m duozhi.eval.scorer <topic_dir> <output_dir> --semantic
python -m duozhi.eval.conclusion <dataset_root> <output_root>
python -m duozhi.eval.extra <dataset_root> <output_root>
DUOZHI_MODE=single python -m duozhi.run_all <dataset_dir> runs/single  # Single-agent baseline
```

Each topic produces structured JSON artifacts:
`evidence.json`, `conclusions.json`, `confidence.json`, `resolution.json`, `causal.json`, `graph.json`, `trace.json`, and `audit.jsonl`.

## Deployment

- **Local / Live Demo**: `python -m duozhi.console` (or `console.bat` on Windows)
- **Docker**: `docker compose up -d --build` (set `DUOZHI_CONSOLE_PASSWORD` for protected server deployments)
- **Scale & Caching**: Full 6-topic screening processes ~1.5M characters (~1.5M tokens) on first run; disk caching prevents duplicate LLM charges when iterating on downstream arbitration or formatting stages.
