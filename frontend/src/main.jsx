import React, { useCallback, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity, ArrowDownToLine, ArrowRight, BrainCircuit, Check, ChevronLeft,
  ChevronRight, CircleAlert, CircleCheck, Clock3, Cloud, Download, FileCheck2,
  Files, FolderClosed, FolderSearch, HardDrive, Layers3, LockKeyhole, LogOut,
  MoreHorizontal, Play, RotateCcw, ScanSearch, Search, Settings2, ShieldCheck,
  Sparkles, WandSparkles, X,
} from "lucide-react";
import "@fontsource/vazirmatn/400.css";
import "@fontsource/vazirmatn/500.css";
import "@fontsource/vazirmatn/600.css";
import "@fontsource/vazirmatn/700.css";
import "@fontsource/dm-sans/400.css";
import "@fontsource/dm-sans/500.css";
import "@fontsource/dm-sans/600.css";
import "@fontsource/dm-sans/700.css";
import { categoryLabel, copy, languageDirection } from "./i18n.js";
import "./style.css";

const PAGE_SIZE = 18;
const stages = [
  ["scanner", ScanSearch, "scanAgent"], ["extractor", FolderSearch, "extractAgent"],
  ["dedupe", Files, "dedupeAgent"], ["classifier", BrainCircuit, "classifyAgent"],
  ["reviewer", ShieldCheck, "reviewAgent"], ["executor", ArrowRight, "executeAgent"],
];

let csrfToken = "";
async function api(path, body, method = body === undefined ? "GET" : "POST") {
  const response = await fetch(`/api/${path}`, {
    method,
    credentials: "same-origin",
    headers: { ...(method !== "GET" ? { "Content-Type": "application/json", "X-CSRF-Token": csrfToken } : {}) },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}
const humanSize = bytes => bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
const fmt = (number, lang) => Number(number || 0).toLocaleString(lang === "fa" ? "fa-IR" : lang === "ar" ? "ar" : lang);
const dateTime = (unix, lang) => unix ? new Date(unix * 1000).toLocaleString(lang === "fa" ? "fa-IR" : lang) : "";

function Brand({ small = false }) {
  return <div className={`brand ${small ? "brand-small" : ""}`} aria-label="Avenfold">
    <svg viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <path d="M13 16h23l13 13v20H13z" stroke="currentColor" strokeWidth="4.5" strokeLinejoin="round" />
      <path d="M36 16v13h13M22 39h19" stroke="currentColor" strokeWidth="4.5" strokeLinecap="square" />
    </svg>
  </div>;
}

function LanguagePicker({ lang, setLang }) {
  return <div className="language-picker" aria-label="Language">
    {["fa", "en", "ar", "fr"].map(code =>
      <button key={code} className={lang === code ? "selected" : ""} onClick={() => setLang(code)}
        lang={code} aria-pressed={lang === code}>{code.toUpperCase()}</button>
    )}
  </div>;
}

function AuthScreen({ auth, onAuth, lang, setLang }) {
  const t = copy[lang];
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  async function submit(event) {
    event.preventDefault();
    setWorking(true); setError("");
    try {
      const result = await api(auth.configured ? "auth/login" : "auth/setup", { username, password });
      csrfToken = result.csrf;
      onAuth(result);
    } catch (err) { setError(err.message); }
    finally { setWorking(false); }
  }
  return <main className="auth-page">
    <div className="auth-top"><Brand small /><span>AVENFOLD</span><LanguagePicker lang={lang} setLang={setLang} /></div>
    <div className="auth-layout">
      <section className="auth-story">
        <div className="auth-orbit"><div className="orbit-ring a" /><div className="orbit-ring b" /><div className="orbit-core"><Layers3 size={70} strokeWidth={1.1} /></div><span className="orbit-dot one" /><span className="orbit-dot two" /></div>
        <div className="story-copy"><span className="eyebrow">{t.localOnly}</span><h1>{t.welcome}</h1><p>{t.subtitle}</p></div>
      </section>
      <section className="auth-form-wrap">
        <form className="auth-form" onSubmit={submit}>
          <div className="auth-symbol"><LockKeyhole size={24} /></div>
          <h2>{auth.configured ? t.signIn : t.createAccount}</h2>
          <p>{auth.configured ? t.localOnly : t.passwordHint}</p>
          <label>{t.username}<input autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} required minLength={2} maxLength={64} autoFocus /></label>
          <label>{t.password}<input type="password" autoComplete={auth.configured ? "current-password" : "new-password"}
            value={password} onChange={e => setPassword(e.target.value)} required minLength={auth.configured ? 1 : 12} /></label>
          {error && <div className="form-error" role="alert">{error}</div>}
          <button className="primary full" disabled={working}>{working ? <span className="spinner" /> : <ArrowRight size={18} />}{auth.configured ? t.enter : t.create}</button>
          <div className="auth-footer"><ShieldCheck size={17} /> {t.privacyNote}</div>
        </form>
      </section>
    </div>
  </main>;
}

function Stat({ icon: Icon, value, label, tone, lang }) {
  return <div className={`stat ${tone || ""}`}><div className="stat-icon"><Icon size={19} /></div>
    <strong>{fmt(value, lang)}</strong><span>{label}</span></div>;
}

const PHASE_ORDER = { extract: 1, duplicates: 2, ai: 3 };
function JobPanel({ job, t, lang }) {
  const p = job.progress || { phase: "start", current: 0, total: 0, percent: 0 };
  const scanSteps = [["extract", FolderSearch, t.phaseExtract], ["duplicates", Files, t.phaseDuplicates], ["ai", BrainCircuit, t.phaseAi]];
  const steps = job.kind === "execute" ? [["move", ArrowRight, t.phaseMove]]
    : job.kind === "undo" ? [["restore", RotateCcw, t.phaseRestore]]
    : scanSteps;
  const indeterminate = !p.total;
  const order = PHASE_ORDER[p.phase] || 0;
  const percentSign = lang === "fa" || lang === "ar" ? "٪" : "%";
  // Weighted whole-job progress: extraction is the first quarter, duplicate
  // detection is quick, and the model pass is the bulk of the wait.
  const PHASE_WEIGHTS = { extract: [0, 25], duplicates: [25, 5], ai: [30, 70], move: [0, 100], restore: [0, 100] };
  const [base, span] = PHASE_WEIGHTS[p.phase] || [0, 8];
  const overall = p.total ? Math.min(100, Math.round(base + (span * p.percent) / 100)) : 0;
  return <div className="job-panel" role="status" aria-live="polite">
    <div className="jp-head">
      <span className="jp-percent" key={overall}>{indeterminate ? "…" : `${fmt(overall, lang)}${percentSign}`}</span>
      <div className="jp-meta">
        <strong>{job.title}</strong>
        {p.total > 0 && <span className="jp-count">{fmt(p.current, lang)} {t.of} {fmt(p.total, lang)}</span>}
      </div>
    </div>
    <div className={`jp-bar${indeterminate ? " jp-indeterminate" : ""}`}>
      <span style={{ width: indeterminate ? "35%" : `${Math.max(overall, 2)}%` }} />
    </div>
    <div className="jp-steps">
      {steps.map(([key, Icon, label]) => {
        const stepOrder = PHASE_ORDER[key] || (key === p.phase ? 99 : 0);
        const state = key === p.phase ? "active" : (stepOrder && order && stepOrder < order) ? "done" : "";
        return <span key={key} className={`jp-step ${state}`}><Icon size={14} />{label}</span>;
      })}
    </div>
    <span className="jp-log">{job.log?.at(-1)?.text || ""}</span>
  </div>;
}

function Modal({ modal, close, t }) {
  if (!modal) return null;
  return <div className="modal-overlay" onMouseDown={close} role="presentation">
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" onMouseDown={e => e.stopPropagation()}>
      <button className="icon-button close" onClick={close} aria-label={t.close}><X size={19} /></button>
      <div className="modal-icon"><CircleAlert size={24} /></div>
      <h2 id="modal-title">{modal.title}</h2><p>{modal.message}</p>
      <div className="modal-actions"><button className="secondary" onClick={close}>{t.cancel}</button>
        <button className="primary" onClick={async () => { close(); await modal.action(); }}>{t.confirm} <ArrowRight size={17} /></button></div>
    </div>
  </div>;
}

function Overview({ report, t, lang, navigate, scan }) {
  const summary = report?.summary || {};
  const categories = Object.entries(report?.categories || {}).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...categories.map(([, amount]) => amount), 1);
  const jobs = report?.jobs?.slice(-4).reverse() || [];
  return <>
    <section className="intro"><div><div className="eyebrow"><span className="status-dot" /> {t.localOnly}</div>
      <h1>{t.welcome}</h1><p>{t.subtitle}</p></div>
      <button className="primary scan-action" onClick={scan}><ScanSearch size={19} />{t.startScan}</button></section>
    <div className="hero-stats">
      <Stat icon={Files} value={summary.items} label={t.total} lang={lang} />
      <Stat icon={FileCheck2} value={summary.approved} label={t.ready} tone="live" lang={lang} />
      <Stat icon={Clock3} value={summary.needs_review} label={t.pending} lang={lang} />
      <Stat icon={Layers3} value={summary.duplicates} label={t.duplicates} lang={lang} />
    </div>
    <div className="overview-grid">
      <div className="surface atlas-card">
        <div className="section-heading"><div><span className="eyebrow">01 / ATLAS</span><h2>{t.categoryMap}</h2></div><button className="text-button" onClick={() => navigate("files")}>{t.openReview}<ArrowRight size={16} /></button></div>
        {categories.length ? <div className="category-bars">{categories.slice(0, 7).map(([category, value], i) =>
          <div className="category-line" key={category}><span className="bar-index">{String(i + 1).padStart(2, "0")}</span>
            <span className="bar-label">{categoryLabel(category, lang)}</span><span className="bar-track">
              <span style={{ "--percent": `${value / max * 100}%`, "--delay": `${i * 45}ms` }} /></span><strong>{fmt(value, lang)}</strong></div>
        )}</div> : <div className="empty-state"><FolderSearch size={30} /><strong>{t.noPlan}</strong><span>{t.noPlanHint}</span></div>}
      </div>
      <div className="overview-stack">
        <div className="surface compact-panel"><div className="section-heading"><div><span className="eyebrow">02 / REVIEW</span><h2>{t.reviewQueue}</h2></div></div>
          <div className="queue-line"><div className="queue-icon amber"><CircleAlert size={19} /></div><span>{t.confidence}</span><strong>{fmt(report?.low_confidence, lang)}</strong></div>
          <div className="queue-line"><div className="queue-icon"><FolderClosed size={19} /></div><span>{t.folders}</span><strong>{fmt(report?.pending_directories, lang)}</strong></div>
          <div className="queue-line"><div className="queue-icon"><MoreHorizontal size={19} /></div><span>{t.similar}</span><strong>{fmt(report?.similar_names, lang)}</strong></div>
        </div>
        <div className="surface compact-panel"><div className="section-heading"><div><span className="eyebrow">03 / ACTIVITY</span><h2>{t.recentActivity}</h2></div><button className="icon-button" aria-label={t.activity} onClick={() => navigate("activity")}><ArrowRight size={18} /></button></div>
          {jobs.length ? jobs.map(job => <div className="mini-job" key={job.id}><span className={`job-dot ${job.status}`} /><span>{job.kind}</span><span>{dateTime(job.created, lang)}</span></div>) : <p className="muted">{t.noActivity}</p>}
        </div>
      </div>
    </div>
  </>;
}

function FilesView({ rows, categories, plans, report, lang, t, refresh, notify, confirm, run }) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [planName, setPlanName] = useState("");
  const filtered = useMemo(() => rows.filter(row => {
    const text = `${row.name} ${row.topic} ${row.category} ${row.source}`.toLowerCase();
    if (search && !text.includes(search.toLowerCase())) return false;
    if (filter === "approved") return !!row.approved;
    if (filter === "pending") return !row.approved;
    if (filter === "duplicates") return !!row.duplicate_of;
    if (filter === "sensitive") return row.category?.startsWith("10_") || row.rule_category?.startsWith("10_");
    if (filter === "low") return Number(row.confidence || 0) < .7;
    return true;
  }), [rows, search, filter]);
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const visible = filtered.slice((Math.min(page, pages) - 1) * PAGE_SIZE, Math.min(page, pages) * PAGE_SIZE);
  async function edit(row, patch, force = false) {
    try {
      const result = await api("plan/rows", { rows: [{ id: row.id, approved: row.approved, category: row.category, topic: row.topic, ...patch }], force });
      await refresh();
      if (result.rejected?.length) notify(t.confirmRisk);
    } catch (error) { notify(error.message); }
  }
  function toggle(row) {
    const risky = row.kind === "dir" || row.category?.startsWith("10_") || row.rule_category?.startsWith("10_") || row.category?.startsWith("99_");
    if (!row.approved && risky) confirm({ title: t.needsReview, message: t.confirmRisk, action: () => edit(row, { approved: true }, true) });
    else edit(row, { approved: !row.approved });
  }
  return <>
    <section className="page-heading"><span className="eyebrow">WORKSPACE / 01</span><h1>{t.files}</h1><p>{t.scanDescription}</p></section>
    <div className="review-summary"><span><i className="status-dot" />{fmt(report?.summary?.approved, lang)} {t.ready}</span>
      <span><i className="amber-dot" />{fmt(report?.summary?.needs_review, lang)} {t.pending}</span>
      <span>{humanSize(report?.approved_bytes || 0)} {t.size}</span></div>
    <div className="surface review-panel">
      <div className="review-toolbar"><div className="search-box"><Search size={18} /><input aria-label={t.search} placeholder={t.search} value={search} onChange={e => { setSearch(e.target.value); setPage(1); }} /></div>
        <select aria-label={t.plans} value={planName} onChange={e => setPlanName(e.target.value)}><option value="">{t.plans}</option>{plans.map(p => <option key={p.name} value={p.name}>{p.name}</option>)}</select>
        <button className="secondary" disabled={!planName} onClick={async () => { try { await api("plan/open", { plan: planName }); await refresh(); notify(t.success); } catch (e) { notify(e.message); } }}>{t.load}</button>
        <a className="secondary button-link" href="/api/download/csv" target="_blank" rel="noreferrer"><Download size={17} />CSV</a></div>
      <div className="filter-strip">{[["all", t.all], ["pending", t.needsReview], ["approved", t.approved], ["duplicates", t.duplicates], ["sensitive", t.sensitive], ["low", t.low]].map(([key, label]) =>
        <button key={key} onClick={() => { setFilter(key); setPage(1); }} className={filter === key ? "active" : ""}>{label}</button>)}</div>
      <div className="table-head"><span>{t.name}</span><span>{t.category}</span><span>{t.topic}</span><span>{t.status}</span></div>
      <div className="file-list">{visible.map(row => <FileRow key={`${row.source}-${row.id}`} row={row} categories={categories} t={t} lang={lang} edit={edit} toggle={toggle} />)}</div>
      {!visible.length && <div className="empty-state"><FolderSearch size={28} /><strong>{rows.length ? t.noRows : t.noPlan}</strong><span>{rows.length ? "" : t.noPlanHint}</span></div>}
      <div className="table-footer"><span>{fmt(filtered.length, lang)} {t.fileCount}</span><div className="pager">
        <button aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(n => n - 1)}><ChevronLeft size={17} /></button>
        <span>{t.page} {fmt(Math.min(page, pages), lang)} {t.of} {fmt(pages, lang)}</span>
        <button aria-label="Next page" disabled={page >= pages} onClick={() => setPage(n => n + 1)}><ChevronRight size={17} /></button></div></div>
    </div>
    <div className="review-actions"><span><ShieldCheck size={18} />{t.privacyNote}</span>
      <button className="primary" disabled={!report?.summary?.approved} onClick={() => confirm({ title: t.move, message: t.moveWarning, action: () => run("execute", { confirm: true }) })}>
        <ArrowRight size={18} />{t.move}</button></div>
  </>;
}

function FileRow({ row, categories, t, lang, edit, toggle }) {
  const [topic, setTopic] = useState(row.topic || "");
  useEffect(() => setTopic(row.topic || ""), [row.topic]);
  return <div className={`file-row ${row.approved ? "is-approved" : ""}`}>
    <div className="file-identity"><div className={`file-type ${row.duplicate_of ? "duplicate" : ""}`}>{row.kind === "dir" ? <FolderClosed size={20} /> : row.duplicate_of ? <Layers3 size={20} /> : <Files size={20} />}</div>
      <div className="file-text"><strong title={row.name}>{row.name}</strong><span title={row.target_rel}>{t.destination}: {row.target_rel}</span>
        {row.duplicate_of && <small>{t.exactDuplicate}</small>}</div></div>
    <div><select aria-label={t.category} value={row.category} onChange={e => edit(row, { category: e.target.value })}>
      {categories.map(c => <option key={c} value={c}>{categoryLabel(c, lang)}</option>)}</select></div>
    <div><input aria-label={t.topic} value={topic} onChange={e => setTopic(e.target.value)} onBlur={() => topic !== row.topic && edit(row, { topic })} onKeyDown={e => e.key === "Enter" && e.currentTarget.blur()} /></div>
    <div className="row-end"><span className="confidence">{Math.round(Number(row.confidence || 0) * 100)}%</span>
      <button className={`approve-toggle ${row.approved ? "yes" : ""}`} aria-label={`${t.approved}: ${row.name}`} aria-pressed={!!row.approved} onClick={() => toggle(row)}><span /></button></div>
  </div>;
}

function AgentsView({ t, report, lang }) {
  return <><section className="page-heading"><span className="eyebrow">WORKSPACE / 02</span><h1>{t.agents}</h1><p>{t.agentDescription}</p></section>
    <div className="agent-note"><ShieldCheck size={19} />{t.agentsNotAutonomous}</div>
    <div className="agent-grid">{stages.map(([id, Icon, key], index) => <div className="surface agent-card" key={id}>
      <span className="agent-index">{String(index + 1).padStart(2, "0")}</span><div className="agent-icon"><Icon size={26} strokeWidth={1.7} /></div>
      <h3>{t[key]}</h3><p>{report?.agents?.find(a => a.id === id)?.task}</p>
      <span className="agent-state"><CircleCheck size={15} />{t.ready}</span></div>)}</div></>;
}

function ActivityView({ t, report, manifests, lang, confirm, run }) {
  return <><section className="page-heading"><span className="eyebrow">WORKSPACE / 03</span><h1>{t.activity}</h1><p>{t.pipeline}</p></section>
    <div className="hero-stats compact">
      <Stat icon={Activity} value={report?.jobs?.length} label={t.operation} lang={lang} />
      <Stat icon={CircleCheck} value={report?.jobs?.filter(j => j.status === "done").length} label={t.completed} lang={lang} />
      <Stat icon={RotateCcw} value={manifests.length} label={t.undo} lang={lang} />
      <Stat icon={MoreHorizontal} value={report?.similar_names} label={t.similar} lang={lang} />
    </div>
    <div className="surface activity-panel"><div className="section-heading"><h2>{t.recentActivity}</h2></div>
      {report?.jobs?.length ? report.jobs.slice().reverse().map(j => <div className="activity-row" key={j.id}>
        <div className="activity-icon"><Activity size={19} /></div><strong>{j.kind}</strong><span>{dateTime(j.created, lang)}</span>
        <span className={`job-state ${j.status}`}>{j.status === "done" ? t.completed : j.status === "running" ? t.running : t.failed}</span>
        <small>{fmt(j.events, lang)} {t.events}</small></div>) : <div className="empty-state">{t.noJobs}</div>}</div>
    <div className="surface activity-panel"><div className="section-heading"><h2>{t.undo}</h2></div>
      {manifests.map(m => <div className="activity-row" key={m.name}><div className="activity-icon"><RotateCcw size={19} /></div>
        <strong title={m.name}>{m.name}</strong><span>{dateTime(m.mtime, lang)}</span>
        <button className="secondary" onClick={() => confirm({ title: t.undo, message: t.undoWarning, action: () => run("undo", { confirm: true, manifest: m.name }) })}>{t.undo}</button></div>)}
      {!manifests.length && <div className="empty-state">{t.noActivity}</div>}</div></>;
}

function SettingsView({ t, settings, onSave }) {
  const [form, setForm] = useState(settings || {});
  useEffect(() => setForm(settings || {}), [settings]);
  const update = (key, value) => setForm(current => ({ ...current, [key]: value }));
  return <><section className="page-heading"><span className="eyebrow">WORKSPACE / 04</span><h1>{t.settings}</h1><p>{t.privacyNote}</p></section>
    <div className="settings-grid"><form className="surface settings-panel" onSubmit={e => { e.preventDefault(); onSave(form); }}>
      <div className="section-heading"><div><span className="eyebrow">MODEL / PROVIDER</span><h2>{t.provider}</h2></div><BrainCircuit size={23} /></div>
      <div className="provider-choices"><button type="button" className={form.provider !== "openai-compatible" ? "selected" : ""} onClick={() => update("provider", "ollama")}><HardDrive size={21} />{t.localProvider}</button>
        <button type="button" className={form.provider === "openai-compatible" ? "selected" : ""} onClick={() => update("provider", "openai-compatible")}><Cloud size={21} />{t.compatibleProvider}</button></div>
      <label>{t.folder}<input value={form.folder || ""} onChange={e => update("folder", e.target.value)} dir="auto" /></label>
      <label>{t.model}<input value={form.model || ""} onChange={e => update("model", e.target.value)} dir="auto" /></label>
      {form.provider === "openai-compatible" && <><label>{t.apiUrl}<input type="url" placeholder="https://api.example.com/v1" value={form.base_url || ""} onChange={e => update("base_url", e.target.value)} dir="ltr" /></label>
        <label>{t.apiKey}<input type="password" autoComplete="off" placeholder={form.api_key_set ? "••••••••••••" : t.keyPlaceholder} value={form.api_key || ""} onChange={e => update("api_key", e.target.value)} dir="ltr" /></label>
        <p className="muted"><ShieldCheck size={17} />{t.keyNote}</p></>}
      <button className="primary" type="submit"><Check size={17} />{t.save}</button>
    </form>
    <div className="settings-side"><div className="surface info-panel"><ShieldCheck size={26} /><h3>{t.privacy}</h3><p>{t.privacyNote}</p></div>
      <div className="surface info-panel"><Cloud size={26} /><h3>{t.online}</h3><p>{t.onlineNote}</p></div></div></div></>;
}

function App() {
  const [lang, setLang] = useState(() => localStorage.getItem("avenfold_lang") || "fa");
  const [auth, setAuth] = useState(null);
  const [tab, setTab] = useState("overview");
  const [data, setData] = useState({ rows: [], summary: {} });
  const [report, setReport] = useState(null);
  const [settings, setSettings] = useState(null);
  const [plans, setPlans] = useState([]);
  const [manifests, setManifests] = useState([]);
  const [categories, setCategories] = useState([]);
  const [modal, setModal] = useState(null);
  const [notice, setNotice] = useState("");
  const [job, setJob] = useState(null);
  const [scanOpen, setScanOpen] = useState(false);
  const [scanForm, setScanForm] = useState({ folder: "", use_llm: true, deep: false, cloud_consent: false });
  const t = copy[lang];
  useEffect(() => { localStorage.setItem("avenfold_lang", lang); document.documentElement.lang = lang; document.documentElement.dir = languageDirection(lang); }, [lang]);
  useEffect(() => { api("auth/status").then(result => { csrfToken = result.csrf; setAuth(result); }).catch(error => setNotice(error.message)); }, []);
  const refresh = useCallback(async () => {
    const [plan, stats, config, saved, history, taxonomy] = await Promise.all([
      api("plan"), api("report"), api("settings"), api("plans"), api("manifests"), api("categories"),
    ]);
    setData(plan); setReport(stats); setSettings(config); setPlans(saved.plans); setManifests(history.manifests); setCategories(taxonomy.categories);
    setScanForm(current => ({ ...current, folder: config.folder || "" }));
  }, []);
  useEffect(() => { if (auth?.authenticated) refresh().catch(e => setNotice(e.message)); }, [auth, refresh]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 5400);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    if (!job?.id) return;
    const timer = setInterval(async () => {
      try {
        const result = await api(`job?id=${encodeURIComponent(job.id)}`);
        setJob(result.job);
        if (result.job.status !== "running") {
          clearInterval(timer);
          await refresh();
          if (result.job.status === "error") setNotice(result.job.error);
          else setNotice(t.success);
        }
      } catch (error) { setNotice(error.message); clearInterval(timer); }
    }, 1000);
    return () => clearInterval(timer);
  }, [job?.id, refresh]);
  useEffect(() => {
    if (!auth) return;
    const timer = setInterval(() => {
      if (auth.authenticated) api("ping", {}).catch(() => {});
      else api("auth/status").then(r => { csrfToken = r.csrf || csrfToken; }).catch(() => {});
    }, 30000);
    return () => clearInterval(timer);
  }, [auth]);
  async function run(operation, payload) {
    try { const result = await api(operation, payload); setJob(result.job); setScanOpen(false); }
    catch (error) { setNotice(error.message); }
  }
  async function saveSettings(form) {
    try { const updated = await api("settings", form); setSettings(updated); setNotice(t.settingsSaved); }
    catch (error) { setNotice(error.message); }
  }
  async function logout() {
    await api("auth/logout", {});
    csrfToken = ""; setAuth({ authenticated: false, configured: true }); setData({ rows: [], summary: {} }); setReport(null);
  }
  const navigate = view => { setTab(view); window.scrollTo(0, 0); };
  if (!auth) return <div className="boot"><Brand /><span className="spinner" /></div>;
  if (!auth.authenticated) return <AuthScreen auth={auth} onAuth={setAuth} lang={lang} setLang={setLang} />;
  const menu = [["overview", Layers3, t.overview], ["files", Files, t.files], ["agents", BrainCircuit, t.agents], ["activity", Activity, t.activity], ["settings", Settings2, t.settings]];
  return <div className="app-shell">
    <aside className="sidebar"><div className="sidebar-brand"><Brand small /><span>AVENFOLD<small>{t.workspace}</small></span></div>
      <div className="sidebar-label">{t.workspace}</div>
      <nav aria-label={t.workspace}>{menu.map(([key, Icon, label]) => <button key={key} className={tab === key ? "active" : ""} onClick={() => navigate(key)}><Icon size={19} /><span>{label}</span>{tab === key && <span className="nav-active" />}</button>)}</nav>
      <div className="sidebar-bottom"><div className="local-status"><span className="status-dot" />{t.localOnly}</div>
        <button className="logout" onClick={logout}><LogOut size={17} />{t.signOut}</button></div>
    </aside>
    <div className="main-wrap"><header className="topbar"><div className="mobile-brand"><Brand small /><strong>AVENFOLD</strong></div>
      <div className="breadcrumbs">{t.workspace}<ChevronRight size={15} /><strong>{menu.find(m => m[0] === tab)?.[2]}</strong></div>
      <div className="topbar-right"><span className="version">{t.version} 0.4</span><LanguagePicker lang={lang} setLang={setLang} />
        <button className="avatar" title={settings?.username}>{(settings?.username || "A").slice(0, 1).toUpperCase()}</button></div></header>
      <main className="content">
        {tab === "overview" && <Overview report={report} t={t} lang={lang} navigate={navigate} scan={() => setScanOpen(true)} />}
        {tab === "files" && <FilesView rows={data.rows || []} categories={categories} plans={plans} report={report} t={t} lang={lang}
          refresh={refresh} notify={setNotice} confirm={setModal} run={run} />}
        {tab === "agents" && <AgentsView t={t} report={report} lang={lang} />}
        {tab === "activity" && <ActivityView t={t} report={report} manifests={manifests} lang={lang} confirm={setModal} run={run} />}
        {tab === "settings" && <SettingsView t={t} settings={settings} onSave={saveSettings} />}
      </main>
      <div className="mobile-nav">{menu.map(([key, Icon, label]) => <button key={key} onClick={() => navigate(key)} className={tab === key ? "active" : ""}><Icon size={20} /><span>{label}</span></button>)}</div>
    </div>
    {job?.status === "running" && <JobPanel job={job} t={t} lang={lang} />}
    {notice && <div className="toast" role="status"><CircleAlert size={18} />{notice}<button aria-label={t.close} onClick={() => setNotice("")}><X size={16} /></button></div>}
    <Modal modal={modal} close={() => setModal(null)} t={t} />
    {scanOpen && <div className="modal-overlay" onMouseDown={() => setScanOpen(false)}><form className="modal scan-modal" onMouseDown={e => e.stopPropagation()} onSubmit={e => {
      e.preventDefault();
      if (scanForm.deep) { setModal({ title: t.deep, message: t.confirmRisk, action: () => run("scan", { ...scanForm, model: settings?.model }) }); setScanOpen(false); }
      else run("scan", { ...scanForm, model: settings?.model });
    }}><button type="button" className="icon-button close" onClick={() => setScanOpen(false)} aria-label={t.close}><X size={18} /></button>
      <div className="modal-icon"><ScanSearch size={24} /></div><h2>{t.startScan}</h2><p>{t.scanDescription}</p>
      <label>{t.folder}<input required value={scanForm.folder} onChange={e => setScanForm(s => ({ ...s, folder: e.target.value }))} dir="auto" /></label>
      <label className="check-line"><input type="checkbox" checked={scanForm.use_llm} onChange={e => setScanForm(s => ({ ...s, use_llm: e.target.checked }))} />{settings?.provider === "openai-compatible" ? t.compatibleProvider : t.localProvider}</label>
      <label className="check-line"><input type="checkbox" checked={scanForm.deep} onChange={e => setScanForm(s => ({ ...s, deep: e.target.checked }))} />{t.deep}</label>
      {settings?.provider === "openai-compatible" && scanForm.use_llm && <label className="check-line"><input type="checkbox" required checked={scanForm.cloud_consent} onChange={e => setScanForm(s => ({ ...s, cloud_consent: e.target.checked }))} />{t.cloudConsent}<small>{t.cloudNote}</small></label>}
      <button className="primary full"><ScanSearch size={18} />{t.scan}</button></form></div>}
  </div>;
}

createRoot(document.getElementById("root")).render(<App />);
