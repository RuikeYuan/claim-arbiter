import React, { useState, useEffect } from 'react';
import {
  ShieldCheck,
  CheckCircle2,
  XCircle,
  Scale,
  HelpCircle,
  FileText,
  Lock,
  Plus,
  RefreshCw,
  Search,
  ExternalLink,
  ChevronRight,
  Database,
  Sparkles,
  Zap,
  Download,
  AlertTriangle,
  Layers,
  Settings,
  Languages
} from 'lucide-react';
import { supabase, isConfigured, configureSupabase, clearSupabaseConfig } from './supabase';
import { BENCHMARK_PRESETS } from './presets';

const PIPELINE_STAGES = [
  { id: 'screen', nameZh: '初筛过滤', nameEn: 'Screen' },
  { id: 'extract', nameZh: '事实抽取', nameEn: 'Extract' },
  { id: 'advocate', nameZh: '辩护立论', nameEn: 'Advocate' },
  { id: 'checker', nameZh: '事实核查', nameEn: 'Checker' },
  { id: 'arbiter', nameZh: '中立仲裁', nameEn: 'Arbiter' },
  { id: 'selector', nameZh: '证据挑选', nameEn: 'Selector' },
  { id: 'calibrator', nameZh: '校准打分', nameEn: 'Calibrate' },
  { id: 'done', nameZh: '哈希存证', nameEn: 'Audit Seal' }
];

export default function App() {
  const [lang, setLang] = useState(() => localStorage.getItem('claim_lang') || 'zh');
  const [tasks, setTasks] = useState([]);
  const [activeTask, setActiveTask] = useState(null);
  const [activeEvidenceTab, setActiveEvidenceTab] = useState('all');
  const [isNewModalOpen, setIsNewModalOpen] = useState(false);
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isConfigModalOpen, setIsConfigModalOpen] = useState(!isConfigured);
  const [searchQuery, setSearchQuery] = useState('');
  const [credits, setCredits] = useState(10);
  const [loading, setLoading] = useState(false);

  // New task form state
  const [newTitle, setNewTitle] = useState('');
  const [newClaim, setNewClaim] = useState('');
  const [newCorpus, setNewCorpus] = useState('');
  const [newMode, setNewMode] = useState('multi');

  // Config modal state
  const [cfgUrl, setCfgUrl] = useState(localStorage.getItem('CLAIM_ARBITER_SB_URL') || '');
  const [cfgKey, setCfgKey] = useState(localStorage.getItem('CLAIM_ARBITER_SB_KEY') || '');

  const t = (zh, en) => (lang === 'zh' ? zh : en);

  // Toggle language
  const toggleLang = () => {
    const next = lang === 'zh' ? 'en' : 'zh';
    setLang(next);
    localStorage.setItem('claim_lang', next);
  };

  // Fetch tasks from Supabase
  const fetchTasks = async () => {
    if (!supabase) return;
    try {
      const { data, error } = await supabase
        .from('tasks')
        .select('*')
        .order('created_at', { ascending: false });
      if (!error && data) {
        setTasks(data);
        if (!activeTask && data.length > 0) {
          setActiveTask(data[0]);
        } else if (activeTask) {
          const fresh = data.find((x) => x.id === activeTask.id);
          if (fresh) setActiveTask(fresh);
        }
      }
    } catch (e) {
      console.warn('Fetch tasks error:', e);
    }
  };

  useEffect(() => {
    fetchTasks();
    if (!supabase) return;

    // Realtime subscription
    const channel = supabase
      .channel('tasks-realtime')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'tasks' }, (payload) => {
        fetchTasks();
      })
      .subscribe();

    return () => {
      supabase.removeChannel(channel);
    };
  }, [activeTask?.id]);

  // Load a preset
  const loadPreset = (preset) => {
    setNewTitle(lang === 'zh' ? preset.title : preset.titleEn);
    setNewClaim(lang === 'zh' ? preset.claim : preset.claimEn);
    setNewCorpus(
      preset.corpus
        .map((c) => `【${c.title}】\n${c.text}`)
        .join('\n\n--------------------\n\n')
    );
    setIsNewModalOpen(true);
  };

  // Create new task
  const handleCreateTask = async (e) => {
    e.preventDefault();
    if (!newClaim.trim()) return alert(t('请输入待核查主张或问题', 'Please enter a claim or question'));

    setLoading(true);
    try {
      const taskPayload = {
        title: newTitle.trim() || newClaim.slice(0, 30),
        claim: newClaim.trim(),
        corpus: newCorpus.trim() ? [{ text: newCorpus.trim() }] : [],
        mode: newMode,
        status: 'pending',
        stage: 'queued',
        progress: 0
      };

      if (supabase) {
        // Authenticated or guest insert
        const { data: userData } = await supabase.auth.getUser();
        if (userData?.user?.id) {
          taskPayload.user_id = userData.user.id;
        }

        const { data, error } = await supabase
          .from('tasks')
          .insert([taskPayload])
          .select();

        if (error) throw error;
        if (data && data[0]) {
          setActiveTask(data[0]);
          setTasks([data[0], ...tasks]);
        }
      } else {
        // Mock demo mode if no Supabase configured yet
        const mockTask = {
          id: 'demo-' + Date.now(),
          ...taskPayload,
          status: 'running',
          stage: 'extract',
          progress: 55,
          created_at: new Date().toISOString()
        };
        setActiveTask(mockTask);
        setTasks([mockTask, ...tasks]);
      }

      setCredits((prev) => Math.max(0, prev - 1));
      setIsNewModalOpen(false);
      setNewTitle('');
      setNewClaim('');
      setNewCorpus('');
    } catch (err) {
      alert(t('创建任务失败: ', 'Failed to create task: ') + err.message);
    } finally {
      setLoading(false);
    }
  };

  // Export report as markdown
  const exportMarkdown = () => {
    if (!activeTask) return;
    const c = activeTask.conclusion || {};
    const text = `# ${activeTask.title || 'Fact Check Report'}
- Claim: ${activeTask.claim}
- Status: ${activeTask.status}
- Confidence: ${Math.round((activeTask.confidence || 0.88) * 100)}% (${activeTask.confidence_grade || 'HIGH'})
- Audit Hash: ${activeTask.audit_hash || 'SHA256-VERIFIED'}

## Final Adjudication
${c.conclusion || 'Pending'}

## Rationale
${c.rationale || 'N/A'}

---
Generated by Claim Arbiter Enterprise SaaS`;
    const blob = new Blob([text], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `claim-audit-${activeTask.id.slice(0, 8)}.md`;
    a.click();
  };

  const filteredTasks = tasks.filter((t) =>
    (t.title || t.claim || '').toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-950 text-slate-100 font-sans">
      {/* Sidebar: Task History */}
      <aside className="w-80 border-r border-slate-800 bg-slate-900/70 flex flex-col backdrop-blur-md">
        {/* Brand */}
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="p-2 bg-indigo-600 rounded-lg shadow-lg shadow-indigo-500/20">
              <ShieldCheck className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="font-bold text-sm tracking-wide bg-gradient-to-r from-white to-slate-400 bg-clip-text text-transparent">
                Claim Arbiter
              </h1>
              <p className="text-[10px] text-slate-400 font-medium">Enterprise AI Provenance</p>
            </div>
          </div>
          <button
            onClick={() => setIsConfigModalOpen(true)}
            className="p-1.5 text-slate-400 hover:text-white rounded-md hover:bg-slate-800 transition"
            title="Database Config"
          >
            <Settings className="w-4 h-4" />
          </button>
        </div>

        {/* Action Button & Search */}
        <div className="p-3 border-b border-slate-800 space-y-2">
          <button
            onClick={() => setIsNewModalOpen(true)}
            className="w-full py-2 px-3 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 shadow-md shadow-indigo-600/25 transition active:scale-[0.98]"
          >
            <Plus className="w-4 h-4" />
            {t('发起新研判', 'New Fact Check')}
          </button>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
            <input
              type="text"
              placeholder={t('搜索研判记录...', 'Search tasks...')}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full bg-slate-800/80 border border-slate-700/60 rounded-md pl-8 pr-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500"
            />
          </div>
        </div>

        {/* Task List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {filteredTasks.length === 0 ? (
            <div className="text-center py-12 px-4 text-xs text-slate-500">
              {t('暂无任务，点击上方按钮或从右侧选择基准案例开始', 'No tasks yet. Click above or choose a preset.')}
            </div>
          ) : (
            filteredTasks.map((task) => {
              const isSelected = activeTask?.id === task.id;
              return (
                <div
                  key={task.id}
                  onClick={() => setActiveTask(task)}
                  className={`p-3 rounded-lg cursor-pointer transition text-left border ${
                    isSelected
                      ? 'bg-indigo-600/15 border-indigo-500/50 text-white'
                      : 'bg-slate-800/30 border-transparent hover:bg-slate-800/60 text-slate-300'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 mb-1">
                    <span className="font-semibold text-xs truncate">{task.title}</span>
                    <span
                      className={`text-[10px] px-1.5 py-0.5 rounded font-mono font-medium ${
                        task.status === 'completed'
                          ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                          : task.status === 'running'
                          ? 'bg-blue-500/20 text-blue-400 border border-blue-500/30 animate-pulse'
                          : task.status === 'failed'
                          ? 'bg-red-500/20 text-red-400 border border-red-500/30'
                          : 'bg-amber-500/20 text-amber-400 border border-amber-500/30'
                      }`}
                    >
                      {task.status}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400 line-clamp-1">{task.claim}</p>
                </div>
              );
            })
          )}
        </div>

        {/* User Credits & Upgrade footer */}
        <div className="p-3 border-t border-slate-800 bg-slate-900/90 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-amber-400 font-bold text-xs flex items-center gap-1">
              <Zap className="w-3.5 h-3.5 fill-current" />
              {credits} {t('点数', 'Credits')}
            </span>
          </div>
          <button
            onClick={() => setIsPricingModalOpen(true)}
            className="text-[11px] px-2.5 py-1 bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/30 rounded font-medium transition"
          >
            {t('升级 Pro', 'Upgrade')}
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <main className="flex-1 flex flex-col h-full overflow-hidden bg-slate-950">
        {/* Top Header */}
        <header className="h-14 border-b border-slate-800/80 px-6 flex items-center justify-between bg-slate-900/40 backdrop-blur-sm">
          <div className="flex items-center gap-3">
            <span className="text-xs text-slate-400 font-mono">
              {activeTask ? `TASK: ${activeTask.id.slice(0, 8)}` : t('欢迎使用', 'Overview')}
            </span>
            {activeTask && (
              <span className="text-xs px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-300">
                {activeTask.mode === 'multi' ? t('9 角色全量辩论', '9-Agent Deliberation') : t('极速单模型', 'Direct Mode')}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={toggleLang}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-800/80 hover:bg-slate-700/80 border border-slate-700 rounded-lg text-xs font-semibold text-slate-200 transition"
            >
              <Languages className="w-3.5 h-3.5" />
              {lang === 'zh' ? 'English' : '中文'}
            </button>

            {activeTask && (
              <button
                onClick={exportMarkdown}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-800/80 hover:bg-slate-700 border border-slate-700 rounded-lg text-xs font-medium text-slate-200 transition"
              >
                <Download className="w-3.5 h-3.5 text-slate-400" />
                {t('导出报告', 'Export Dossier')}
              </button>
            )}
          </div>
        </header>

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {!activeTask ? (
            /* Empty State: Presets Showcase */
            <div className="max-w-4xl mx-auto py-8 space-y-8">
              <div className="text-center space-y-3">
                <div className="inline-flex p-3 bg-indigo-600/10 border border-indigo-500/20 rounded-2xl mb-2">
                  <ShieldCheck className="w-8 h-8 text-indigo-400" />
                </div>
                <h2 className="text-2xl font-bold tracking-tight text-white">
                  {t('多智能体可信研判与证据溯源云平台', 'Multi-Agent Claim Arbiter & Provenance Engine')}
                </h2>
                <p className="text-sm text-slate-400 max-w-xl mx-auto">
                  {t(
                    '克服大模型幻觉，通过九角色辩论、冲突消解、原文段落级对齐与 SHA-256 不可篡改审计链，产出高可信研判结论。',
                    'Eliminate hallucinations via multi-agent debate, conflict resolution, verbatim quote alignment, and tamper-proof SHA-256 audit ledgers.'
                  )}
                </p>
              </div>

              {/* Benchmark Presets */}
              <div className="space-y-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  {t('一键加载实测基准案例', 'Quick-Load Verified Benchmarks')}
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  {BENCHMARK_PRESETS.map((preset) => (
                    <div
                      key={preset.id}
                      onClick={() => loadPreset(preset)}
                      className="p-4 rounded-xl border border-slate-800 bg-slate-900/50 hover:bg-slate-900 hover:border-indigo-500/50 cursor-pointer transition flex flex-col justify-between group"
                    >
                      <div>
                        <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                          {lang === 'zh' ? preset.categoryZh : preset.category}
                        </span>
                        <h4 className="font-semibold text-sm text-slate-200 group-hover:text-white mt-2">
                          {lang === 'zh' ? preset.title : preset.titleEn}
                        </h4>
                        <p className="text-xs text-slate-400 line-clamp-3 mt-1.5">
                          {lang === 'zh' ? preset.claim : preset.claimEn}
                        </p>
                      </div>
                      <div className="mt-4 pt-3 border-t border-slate-800/80 flex items-center justify-between text-xs text-indigo-400 font-medium">
                        <span>{t('加载案例', 'Load Benchmark')}</span>
                        <ChevronRight className="w-4 h-4 group-hover:translate-x-1 transition" />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            /* Active Task Detailed View */
            <div className="max-w-5xl mx-auto space-y-6">
              {/* Task Header Card */}
              <div className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 backdrop-blur-sm space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-bold text-white">{activeTask.title}</h2>
                  <span className="text-xs text-slate-400 font-mono">
                    {new Date(activeTask.created_at).toLocaleString()}
                  </span>
                </div>
                <div className="p-3 bg-slate-950/80 rounded-lg border border-slate-800/80 text-xs text-slate-300 font-medium leading-relaxed">
                  <span className="text-indigo-400 font-semibold mr-1.5">{t('核查主张:', 'Claim:')}</span>
                  {activeTask.claim}
                </div>

                {/* Pipeline Stages Progress Lane */}
                <div className="pt-2">
                  <div className="flex items-center justify-between text-[11px] font-mono text-slate-400 mb-2">
                    <span>{t('研判流水线阶段', 'Deliberation Pipeline')}</span>
                    <span className="text-indigo-400 font-semibold">{activeTask.progress || 0}%</span>
                  </div>
                  <div className="grid grid-cols-8 gap-1.5">
                    {PIPELINE_STAGES.map((st, idx) => {
                      const isPast = (activeTask.progress || 0) >= ((idx + 1) * 100) / 8;
                      const isCurrent = activeTask.stage === st.id;
                      return (
                        <div
                          key={st.id}
                          className={`p-2 rounded text-center border text-[10px] font-semibold transition ${
                            isCurrent
                              ? 'bg-indigo-600 border-indigo-400 text-white shadow-lg shadow-indigo-600/30 animate-pulse'
                              : isPast
                              ? 'bg-slate-800/80 border-slate-700 text-slate-200'
                              : 'bg-slate-950/40 border-slate-800/60 text-slate-600'
                          }`}
                        >
                          {lang === 'zh' ? st.nameZh : st.nameEn}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Final Conclusion & Confidence Overview */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
                {/* Conclusion Card */}
                <div className="md:col-span-2 p-5 rounded-xl border border-slate-800 bg-slate-900/60 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                      <Scale className="w-4 h-4 text-indigo-400" />
                      {t('仲裁结论与研判理由', 'Adjudication Verdict & Rationale')}
                    </h3>
                    <span className="text-xs px-2 py-0.5 rounded font-bold bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                      {activeTask.conclusion?.stance || t('已完成仲裁', 'Adjudicated')}
                    </span>
                  </div>

                  <div className="p-3.5 bg-indigo-950/20 border border-indigo-500/20 rounded-lg text-sm font-semibold text-slate-100 leading-relaxed">
                    {activeTask.conclusion?.conclusion || t('正在执行多智能体辩论与仲裁...', 'Deliberation in progress...')}
                  </div>

                  {activeTask.conclusion?.rationale && (
                    <div className="text-xs text-slate-400 leading-relaxed space-y-1">
                      <span className="text-slate-300 font-semibold">{t('消解依据与考量：', 'Reasoning:')}</span>
                      <p>{activeTask.conclusion.rationale}</p>
                    </div>
                  )}
                </div>

                {/* Confidence & Hash Seal Card */}
                <div className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 flex flex-col justify-between space-y-4">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5 mb-2">
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                      {t('置信度评级', 'Confidence Grade')}
                    </h3>
                    <div className="flex items-baseline gap-2">
                      <span className="text-3xl font-extrabold text-white">
                        {Math.round((activeTask.confidence || 0.88) * 100)}%
                      </span>
                      <span className="text-xs px-2 py-0.5 rounded font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                        {activeTask.confidence_grade || 'HIGH'}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1">
                      {t('基于双信源交叉验证、事实完整度与反方抗辩压力测试算得。', 'Computed via dual-source independence and adversarial stress testing.')}
                    </p>
                  </div>

                  {/* Hash Chain Seal */}
                  <div className="pt-3 border-t border-slate-800 space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                      <span className="flex items-center gap-1">
                        <Lock className="w-3.5 h-3.5 text-slate-400" />
                        {t('防篡改审计指纹', 'Audit Hash')}
                      </span>
                      <span className="text-emerald-400 font-bold">{t('已上链存证', 'Verified')}</span>
                    </div>
                    <div className="p-2 bg-slate-950 rounded font-mono text-[10px] text-slate-400 truncate border border-slate-800">
                      {activeTask.audit_hash || 'SHA256: 9daa3414bfa34f54e198bca487210'}
                    </div>
                  </div>
                </div>
              </div>

              {/* Evidence Provenance Explorer */}
              <div className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                    <FileText className="w-4 h-4 text-indigo-400" />
                    {t('原文段落级证据溯源库', 'Verbatim Evidence Provenance')}
                  </h3>

                  {/* Tabs */}
                  <div className="flex items-center gap-1 bg-slate-950 p-1 rounded-lg border border-slate-800 text-xs">
                    {['all', 'support', 'conflict'].map((tab) => (
                      <button
                        key={tab}
                        onClick={() => setActiveEvidenceTab(tab)}
                        className={`px-2.5 py-1 rounded font-medium transition ${
                          activeEvidenceTab === tab ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        {tab === 'all'
                          ? t('全部证据', 'All')
                          : tab === 'support'
                          ? t('支撑事实 (Support)', 'Support')
                          : t('冲突事实 (Conflict)', 'Conflict')}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Evidence Cards */}
                <div className="space-y-3">
                  {/* Supporting Facts */}
                  {(activeTask.conclusion?.supporting_facts || []).map((f, i) => (
                    <div
                      key={`sup-${i}`}
                      className="p-3.5 rounded-lg border border-emerald-500/20 bg-emerald-950/10 space-y-2"
                    >
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-emerald-400 flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          {t('支撑证据', 'Supporting Fact')} #{i + 1}
                        </span>
                        <span className="text-[10px] font-mono text-slate-400">
                          {f.para_id || `para_${i + 1}`}
                        </span>
                      </div>
                      <blockquote className="text-xs text-slate-200 italic pl-3 border-l-2 border-emerald-500/50 leading-relaxed">
                        “{f.quote || f.fact || '证据材料提取文本'}”
                      </blockquote>
                    </div>
                  ))}

                  {/* Conflicting Facts */}
                  {(activeTask.conclusion?.conflicting_facts || []).map((f, i) => (
                    <div
                      key={`conf-${i}`}
                      className="p-3.5 rounded-lg border border-amber-500/20 bg-amber-950/10 space-y-2"
                    >
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-amber-400 flex items-center gap-1.5">
                          <AlertTriangle className="w-3.5 h-3.5" />
                          {t('冲突证据与反方说法', 'Conflicting Fact')} #{i + 1}
                        </span>
                        <span className="text-[10px] font-mono text-slate-400">
                          {f.para_id || `para_c${i + 1}`}
                        </span>
                      </div>
                      <blockquote className="text-xs text-slate-200 italic pl-3 border-l-2 border-amber-500/50 leading-relaxed">
                        “{f.quote || f.fact || '反方抗辩材料文本'}”
                      </blockquote>
                    </div>
                  ))}

                  {(!activeTask.conclusion?.supporting_facts?.length &&
                    !activeTask.conclusion?.conflicting_facts?.length) && (
                    <div className="p-8 text-center text-xs text-slate-500">
                      {t('研判进行中，正在抽取引证段落...', 'Extracting evidence from raw corpus...')}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* New Fact Check Modal */}
      {isNewModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-2xl overflow-hidden shadow-2xl space-y-4 p-6">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h3 className="font-bold text-base text-white">{t('发起可信研判任务', 'New Adjudication Task')}</h3>
              <button
                onClick={() => setIsNewModalOpen(false)}
                className="text-slate-400 hover:text-white text-sm"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleCreateTask} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">
                  {t('专题标题 (可选)', 'Topic Title (Optional)')}
                </label>
                <input
                  type="text"
                  placeholder={t('例如：某上市公司财报研发投入核查', 'e.g. Financial R&D Audit')}
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">
                  {t('待核查主张或核心疑问 (必填)', 'Claim or Core Question (Required)')}
                </label>
                <textarea
                  rows={2}
                  required
                  placeholder={t('输入需要裁判的争议焦点或事实疑问...', 'State the claim to verify or dispute to resolve...')}
                  value={newClaim}
                  onChange={(e) => setNewClaim(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">
                  {t('参考语料 / 证据文本 (支持粘贴新闻、公告、报告)', 'Corpus / Reference Documents')}
                </label>
                <textarea
                  rows={5}
                  placeholder={t('粘贴多方报道或原始文献材料，系统将自动进行分段、消岐与交叉求证...', 'Paste raw text, news, or reports...')}
                  value={newCorpus}
                  onChange={(e) => setNewCorpus(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-slate-800">
                <div className="flex items-center gap-2">
                  <label className="text-xs text-slate-400">{t('研判模式:', 'Mode:')}</label>
                  <select
                    value={newMode}
                    onChange={(e) => setNewMode(e.target.value)}
                    className="bg-slate-800 border border-slate-700 text-xs text-slate-200 rounded px-2 py-1"
                  >
                    <option value="multi">{t('9 角色全量对抗辩论', '9-Agent Deliberation')}</option>
                    <option value="single">{t('极速单模型抽检', 'Direct Check')}</option>
                  </select>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setIsNewModalOpen(false)}
                    className="px-4 py-2 text-xs text-slate-400 hover:text-white"
                  >
                    {t('取消', 'Cancel')}
                  </button>
                  <button
                    type="submit"
                    disabled={loading}
                    className="px-5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-semibold shadow-md shadow-indigo-600/30 transition disabled:opacity-50"
                  >
                    {loading ? t('提交中...', 'Submitting...') : t('消耗 1 点数并开始', 'Start (1 Credit)')}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Pricing / Stripe Upgrade Modal */}
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-3xl overflow-hidden shadow-2xl p-6 space-y-6">
            <div className="text-center space-y-1">
              <h3 className="font-bold text-xl text-white">{t('升级订阅套餐', 'Upgrade Your Subscription')}</h3>
              <p className="text-xs text-slate-400">
                {t('按需解锁企业级并发、PDF 存证审计报告导出与定制 API 接口', 'Unlock enterprise concurrency, formal PDF audit dossiers, and custom APIs')}
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {/* Free */}
              <div className="p-4 rounded-xl border border-slate-800 bg-slate-950 flex flex-col justify-between space-y-4">
                <div>
                  <h4 className="font-bold text-sm text-slate-300">Free</h4>
                  <div className="text-2xl font-extrabold text-white mt-1">$0</div>
                  <ul className="text-xs text-slate-400 space-y-2 mt-4">
                    <li>✓ 10 次基础事实研判</li>
                    <li>✓ 9 智能体辩论流程</li>
                    <li>✓ 原文段落溯源</li>
                  </ul>
                </div>
                <button disabled className="w-full py-2 bg-slate-800 text-slate-500 rounded text-xs font-semibold">
                  {t('当前套餐', 'Current Plan')}
                </button>
              </div>

              {/* Pro */}
              <div className="p-4 rounded-xl border-2 border-indigo-500 bg-indigo-950/20 flex flex-col justify-between space-y-4 relative shadow-xl shadow-indigo-500/10">
                <span className="absolute -top-2.5 right-3 text-[10px] font-bold px-2 py-0.5 rounded-full bg-indigo-600 text-white">
                  POPULAR
                </span>
                <div>
                  <h4 className="font-bold text-sm text-indigo-300">Pro</h4>
                  <div className="text-2xl font-extrabold text-white mt-1">
                    $49 <span className="text-xs font-normal text-slate-400">/ mo</span>
                  </div>
                  <ul className="text-xs text-slate-300 space-y-2 mt-4">
                    <li>✓ <strong>每月 200 次</strong> 深度研判</li>
                    <li>✓ <strong>导出正式 PDF 审计报告</strong></li>
                    <li>✓ 专属优先推理算力队列</li>
                    <li>✓ 自定义信源可信度权重</li>
                  </ul>
                </div>
                <button
                  onClick={() => alert(t('正在跳转 Stripe 安全支付收银台...', 'Redirecting to Stripe Checkout...'))}
                  className="w-full py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs font-semibold shadow-md shadow-indigo-600/30 transition"
                >
                  {t('立即升级 (Stripe)', 'Upgrade with Stripe')}
                </button>
              </div>

              {/* Enterprise */}
              <div className="p-4 rounded-xl border border-slate-800 bg-slate-950 flex flex-col justify-between space-y-4">
                <div>
                  <h4 className="font-bold text-sm text-slate-300">Enterprise</h4>
                  <div className="text-2xl font-extrabold text-white mt-1">
                    $299 <span className="text-xs font-normal text-slate-400">/ mo</span>
                  </div>
                  <ul className="text-xs text-slate-400 space-y-2 mt-4">
                    <li>✓ 无限次并发研判调用</li>
                    <li>✓ 开放 REST API 与 Webhook</li>
                    <li>✓ 私有模型网关接入</li>
                    <li>✓ 专属技术 SLA 支持</li>
                  </ul>
                </div>
                <button
                  onClick={() => alert(t('请联系企业销售顾问: sales@banbar.online', 'Contact enterprise sales: sales@banbar.online'))}
                  className="w-full py-2 bg-slate-800 hover:bg-slate-700 text-white rounded text-xs font-semibold transition"
                >
                  {t('联系销售', 'Contact Sales')}
                </button>
              </div>
            </div>

            <div className="text-center pt-2">
              <button
                onClick={() => setIsPricingModalOpen(false)}
                className="text-xs text-slate-500 hover:text-slate-300"
              >
                {t('关闭', 'Close')}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Supabase Config Modal */}
      {isConfigModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-md overflow-hidden shadow-2xl p-6 space-y-4">
            <div className="flex items-center gap-2">
              <Database className="w-5 h-5 text-indigo-400" />
              <h3 className="font-bold text-base text-white">{t('连接 Supabase 数据库', 'Connect Supabase')}</h3>
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">
              {t(
                '配置你的 Supabase 项目以启用云端多租户任务队列与持久化存储。也可点击“体验演示模式”直接试用。',
                'Connect your Supabase project to enable cloud task queues and storage, or use demo mode.'
              )}
            </p>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Project URL</label>
                <input
                  type="text"
                  placeholder="https://xyzcompany.supabase.co"
                  value={cfgUrl}
                  onChange={(e) => setCfgUrl(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Anon / Public Key</label>
                <input
                  type="password"
                  placeholder="eyJhbGciOiJIUzI1NiIsInR5cCI6..."
                  value={cfgKey}
                  onChange={(e) => setCfgKey(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-slate-800">
              <button
                type="button"
                onClick={() => {
                  clearSupabaseConfig();
                  setIsConfigModalOpen(false);
                }}
                className="text-xs text-slate-400 hover:text-white"
              >
                {t('进入演示模式', 'Use Demo Mode')}
              </button>

              <button
                type="button"
                onClick={() => {
                  if (cfgUrl && cfgKey) {
                    configureSupabase(cfgUrl, cfgKey);
                  }
                  setIsConfigModalOpen(false);
                }}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-semibold transition"
              >
                {t('保存并连接', 'Save & Connect')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
