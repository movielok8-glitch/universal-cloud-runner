import { FormEvent, useCallback, useEffect, useState } from "react";

const API = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
type Project = { id: number; name: string; repo_full_name: string; default_branch: string; workflow_file: string };
type Job = { id: number; project_id: number; status: string; stage: string; provider_run_id: string | null; error: string | null };
type Notice = { kind: "success" | "error" | "info"; text: string };
type WorkflowArtifact = { id: number; name: string; size_in_bytes: number; expired: boolean; created_at: string | null; expires_at: string | null; archive_download_url: string };
type R2Download = { filename: string; size_bytes: number; download_url: string; expires_in_seconds: number };

async function request<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(API + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers },
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { const body = await response.json(); message = body.detail || message; } catch { /* keep status */ }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("ucr_access_token") || "");
  const [password, setPassword] = useState("");
  const [projects, setProjects] = useState<Project[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState(false);
  const [projectForm, setProjectForm] = useState({ name: "", repo_full_name: "", default_branch: "main", workflow_file: ".github/workflows/ucr.yml" });
  const [selectedProject, setSelectedProject] = useState("");
  const [inputsText, setInputsText] = useState("{}");
  const [githubToken, setGithubToken] = useState("");
  const [githubConfigured, setGithubConfigured] = useState(false);
  const [showProjectForm, setShowProjectForm] = useState(false);
  const [artifactJob, setArtifactJob] = useState<number | null>(null);
  const [artifacts, setArtifacts] = useState<WorkflowArtifact[]>([]);

  const refresh = useCallback(async (auth = token) => {
    if (!auth) return;
    try {
      const [p, j, s] = await Promise.all([
        request<Project[]>("/api/projects", auth),
        request<Job[]>("/api/jobs?limit=50", auth),
        request<{ github_token_configured: boolean }>("/api/settings/github-token", auth),
      ]);
      setProjects(p); setJobs(j); setGithubConfigured(s.github_token_configured);
      setSelectedProject(current => current || (p[0] ? String(p[0].id) : ""));
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not load dashboard" }); }
  }, [token]);

  useEffect(() => { if (token) { sessionStorage.setItem("ucr_access_token", token); void refresh(token); } }, [token, refresh]);
  useEffect(() => {
    if (!token) return;
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => window.clearInterval(timer);
  }, [token, refresh]);

  async function login(event: FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      const result = await request<{ access_token: string }>("/api/auth/login", "", { method: "POST", body: JSON.stringify({ password }) });
      setPassword(""); setToken(result.access_token); setNotice({ kind: "success", text: "Signed in successfully." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Login failed" }); }
    finally { setBusy(false); }
  }

  function logout() { sessionStorage.removeItem("ucr_access_token"); setToken(""); setProjects([]); setJobs([]); setGithubToken(""); }

  async function addProject(event: FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      await request<Project>("/api/projects", token, { method: "POST", body: JSON.stringify(projectForm) });
      setProjectForm({ name: "", repo_full_name: "", default_branch: "main", workflow_file: ".github/workflows/ucr.yml" });
      setShowProjectForm(false); await refresh(); setNotice({ kind: "success", text: "Project registered." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not add project" }); }
    finally { setBusy(false); }
  }

  async function saveGithubToken(event: FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      await request("/api/settings/github-token", token, { method: "PUT", body: JSON.stringify({ token: githubToken }) });
      setGithubToken(""); setGithubConfigured(true); setNotice({ kind: "success", text: "GitHub credential stored encrypted." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not save credential" }); }
    finally { setBusy(false); }
  }

  async function dispatch(event: FormEvent) {
    event.preventDefault(); if (!selectedProject) return;
    setBusy(true);
    try {
      const inputs = JSON.parse(inputsText);
      if (!inputs || Array.isArray(inputs) || typeof inputs !== "object") throw new Error("Workflow inputs must be a JSON object.");
      await request<Job>(`/api/projects/${selectedProject}/jobs`, token, { method: "POST", body: JSON.stringify({ inputs }) });
      await refresh(); setNotice({ kind: "success", text: "Workflow dispatch requested. Job status refreshes automatically." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Dispatch failed" }); }
    finally { setBusy(false); }
  }

  async function discover(job: Job) {
    setBusy(true);
    try { await request<Job>(`/api/jobs/${job.id}/discover`, token, { method: "POST" }); await refresh(); setNotice({ kind: "success", text: `Job #${job.id} status synchronized.` }); }
    catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Run not found yet" }); }
    finally { setBusy(false); }
  }


  async function cancelJob(job: Job) {
    setBusy(true);
    try {
      await request<Job>("/api/jobs/" + job.id + "/cancel", token, { method: "POST" });
      await refresh(); setNotice({ kind: "success", text: "Cancellation requested for job #" + job.id + "." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not cancel job" }); }
    finally { setBusy(false); }
  }

  async function retryJob(job: Job) {
    setBusy(true);
    try {
      const retried = await request<Job>("/api/jobs/" + job.id + "/retry", token, { method: "POST" });
      await refresh(); setNotice({ kind: "success", text: "Retry created as job #" + retried.id + "." });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not retry job" }); }
    finally { setBusy(false); }
  }

  async function downloadVideo(job: Job) {
    setBusy(true);
    try {
      const result = await request<R2Download>(`/api/jobs/${job.id}/download`, token);
      window.location.assign(result.download_url);
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Video download is not available" }); }
    finally { setBusy(false); }
  }

  async function loadArtifacts(job: Job) {
    setBusy(true);
    try {
      const result = await request<WorkflowArtifact[]>(`/api/jobs/${job.id}/artifacts`, token);
      setArtifacts(result); setArtifactJob(job.id);
      setNotice({ kind: "success", text: `Loaded ${result.length} artifact(s) for job #${job.id}.` });
    } catch (error) { setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not load artifacts" }); }
    finally { setBusy(false); }
  }

  async function downloadGithubArtifact(jobId: number, artifact: WorkflowArtifact) {
    setBusy(true);
    try {
      const result = await request<{ download_url: string; filename: string }>(
        `/api/jobs/${jobId}/artifacts/${artifact.id}/download`, token
      );
      window.location.assign(result.download_url);
    } catch (error) {
      setNotice({ kind: "error", text: error instanceof Error ? error.message : "Could not download artifact" });
    } finally {
      setBusy(false);
    }
  }


  const running = jobs.filter(j => ["Running", "Dispatching", "Queued", "Cancelling"].includes(j.status)).length;
  const completed = jobs.filter(j => j.status === "Completed").length;
  const failed = jobs.filter(j => j.status === "Failed").length;

  if (!token) return <main className="login-shell"><section className="login-card"><div className="brand-mark">UCR</div><p className="eyebrow">UNIVERSAL CLOUD RUNNER</p><h1>Control your workflows.</h1><p className="muted">Sign in to manage trusted GitHub Actions jobs from one dashboard.</p><form onSubmit={login} className="stack"><label>Admin password<input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" required /></label><button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button></form>{notice && <p className={`notice ${notice.kind}`}>{notice.text}</p>}<p className="footnote">API: {API || "same origin (configure VITE_API_URL if hosted separately)"}</p></section></main>;

  return <main className="app-shell">
    <aside className="sidebar"><div className="brand-row"><div className="brand-mark small">U</div><div><strong>Universal</strong><span>Cloud Runner</span></div></div><div className="nav-label">WORKSPACE</div><a className="nav-item active" href="#overview">▦　Overview</a><a className="nav-item" href="#projects">◫　Projects</a><a className="nav-item" href="#jobs">◷　Workflow jobs</a><div className="sidebar-bottom"><span className="online-dot"/> API dashboard session <button className="ghost full" onClick={logout}>Sign out</button></div></aside>
    <section className="main-area">
      <header className="topbar"><div><p className="eyebrow">WORKSPACE / OVERVIEW</p><h1>Dashboard</h1></div><div className="top-actions"><span className="live-pill"><span className="online-dot"/> Live refresh · 15s</span><button className="secondary" onClick={() => void refresh()} disabled={busy}>Refresh</button></div></header>
      {notice && <div className={`notice banner ${notice.kind}`}><span>{notice.text}</span><button className="ghost" onClick={() => setNotice(null)}>×</button></div>}
      <div className="stats-grid"><article className="stat-card"><span className="stat-label">Projects</span><strong>{projects.length}</strong><span className="stat-foot">Registered repositories</span></article><article className="stat-card"><span className="stat-label">Active jobs</span><strong>{running}</strong><span className="stat-foot">Queued, running or cancelling</span></article><article className="stat-card"><span className="stat-label">Completed</span><strong>{completed}</strong><span className="stat-foot">Successful workflows</span></article><article className="stat-card"><span className="stat-label">Failed</span><strong>{failed}</strong><span className="stat-foot">Needs attention</span></article></div>
      <div className="content-grid">
        <section className="panel" id="projects"><div className="panel-head"><div><p className="eyebrow">REPOSITORY CONNECTIONS</p><h2>Projects</h2></div><button onClick={() => setShowProjectForm(v => !v)} className="secondary">＋ Add project</button></div>
          {showProjectForm && <form className="form-grid" onSubmit={addProject}><label>Project name<input value={projectForm.name} onChange={e => setProjectForm({...projectForm,name:e.target.value})} required /></label><label>GitHub repository<input placeholder="owner/repository" value={projectForm.repo_full_name} onChange={e => setProjectForm({...projectForm,repo_full_name:e.target.value})} required /></label><label>Default branch<input value={projectForm.default_branch} onChange={e => setProjectForm({...projectForm,default_branch:e.target.value})} required /></label><label>Workflow file<input value={projectForm.workflow_file} onChange={e => setProjectForm({...projectForm,workflow_file:e.target.value})} required /></label><button disabled={busy}>Save project</button></form>}
          <div className="project-list">{projects.map(p => <div className="project-row" key={p.id}><div className="repo-icon">GH</div><div className="project-info"><strong>{p.name}</strong><span>{p.repo_full_name} · {p.default_branch}</span></div><span className="workflow-name">{p.workflow_file}</span></div>)}{!projects.length && <div className="empty">No projects yet. Add a GitHub repository to get started.</div>}</div>
        </section>
        <section className="panel" id="settings"><div className="panel-head"><div><p className="eyebrow">PROVIDER ACCESS</p><h2>GitHub connection</h2></div><span className={`status-chip ${githubConfigured ? "good" : "warn"}`}>{githubConfigured ? "Connected" : "Not configured"}</span></div><p className="muted small-text">The PAT is encrypted before storage. It is never shown again after saving.</p><form className="stack" onSubmit={saveGithubToken}><label>GitHub personal access token<input type="password" value={githubToken} onChange={e => setGithubToken(e.target.value)} placeholder={githubConfigured ? "Enter a replacement token" : "Paste token"} minLength={20} required /></label><button className="secondary" disabled={busy}>{githubConfigured ? "Replace credential" : "Save credential"}</button></form><p className="footnote">Use a fine-grained token limited to the repositories and Actions permissions required.</p></section>
      </div>
      <section className="panel dispatch-panel"><div className="panel-head"><div><p className="eyebrow">RUN A TRUSTED WORKFLOW</p><h2>New job</h2></div></div><form className="dispatch-form" onSubmit={dispatch}><label>Project<select value={selectedProject} onChange={e => setSelectedProject(e.target.value)} required><option value="">Select a project</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name} · {p.repo_full_name}</option>)}</select></label><label className="json-field">Workflow inputs (JSON object)<textarea rows={3} value={inputsText} onChange={e => setInputsText(e.target.value)} spellCheck={false}/></label><button disabled={busy || !selectedProject || !githubConfigured}>Dispatch workflow</button></form>{!githubConfigured && <p className="footnote">Connect GitHub above before dispatching a job.</p>}</section>
      <section className="panel jobs-panel" id="jobs"><div className="panel-head"><div><p className="eyebrow">EXECUTION HISTORY</p><h2>Recent jobs</h2></div><span className="muted small-text">Latest 50 jobs</span></div><div className="table-wrap"><table><thead><tr><th>Job</th><th>Project</th><th>Status</th><th>Stage</th><th>Run ID</th><th>Action</th></tr></thead><tbody>{jobs.map(j => <tr key={j.id}><td>#{j.id}</td><td>{projects.find(p => p.id === j.project_id)?.name || `Project ${j.project_id}`}</td><td><span className={`status-chip ${j.status.toLowerCase()}`}>{j.status}</span></td><td>{j.stage}</td><td>{j.provider_run_id || "—"}</td><td>{!j.provider_run_id && ["Queued","Running","Dispatching"].includes(j.status) ? <button className="text-button" onClick={() => void discover(j)} disabled={busy}>Find run</button> : <>{j.provider_run_id && <><button className="text-button" onClick={() => void loadArtifacts(j)} disabled={busy}>Artifacts</button>{j.status === "Completed" && <button className="text-button" onClick={() => void downloadVideo(j)} disabled={busy}>Download video</button>}{["Queued","Running"].includes(j.status) && <button className="text-button danger-text" onClick={() => void cancelJob(j)} disabled={busy}>Cancel</button>}</>}{["Failed","Cancelled"].includes(j.status) && <button className="text-button" onClick={() => void retryJob(j)} disabled={busy}>Retry</button>}{j.status === "Cancelling" && <span className="muted">Cancelling…</span>}{!j.provider_run_id && !["Failed","Cancelled"].includes(j.status) && "—"}</>}</td></tr>)}{!jobs.length && <tr><td colSpan={6} className="empty">No workflow jobs yet.</td></tr>}</tbody></table></div>{artifactJob !== null && <div className="artifact-list"><strong>Artifacts · Job #{artifactJob}</strong>{artifacts.length ? artifacts.map(a => <p key={a.id}><button className="text-button" onClick={() => void downloadGithubArtifact(artifactJob, a)} disabled={busy}>{a.name}</button> · {(a.size_in_bytes / 1024 / 1024).toFixed(2)} MB · {a.expired ? "Expired" : "Available"}{a.expires_at ? ` · Expires ${new Date(a.expires_at).toLocaleDateString()}` : ""}</p>) : <p className="muted">No artifacts were uploaded by this workflow.</p>}</div>}{jobs.some(j => j.error) && <div className="errors">{jobs.filter(j => j.error).slice(0,3).map(j => <p key={j.id}>Job #{j.id}: {j.error}</p>)}</div>}</section>
      <footer>Universal Cloud Runner · Secure workflow orchestration · Dashboard v0.1</footer>
    </section>
  </main>;
}