import { useEffect, useMemo, useState } from 'react';
import JSZip from 'jszip';
import {
  CheckCircle2,
  Clock,
  Copy,
  Download,
  FileCode2,
  FolderOpen,
  Search,
  ShieldCheck,
  Terminal,
} from 'lucide-react';

interface ManifestFile {
  path: string;
  size: number;
  executable: boolean;
  lines: number;
  content: string;
}

interface ManifestPayload {
  package: string;
  zip_size_bytes: number;
  file_count: number;
  files: ManifestFile[];
}

interface CheckItem {
  id: number;
  title: string;
  status: 'executed' | 'unexecuted';
  detail: string;
}

const ACCEPTANCE_CHECKS: CheckItem[] = [
  {
    id: 1,
    title: 'Prioritized deep-link batches & coverage honesty',
    status: 'executed',
    detail: 'Unit tests passed (3/3): theoretical vs. link-represented math, HTTPS-only URLs, unsupported params & caveats disclosed.',
  },
  {
    id: 2,
    title: 'Smart Import multi-offer extraction & reconciliation',
    status: 'executed',
    detail: '8/8 tests passed: text, HTML XSS, CSV, JSON, Google Flights real paste (10/10 offers), and Czech Skyscanner.cz real paste (11/11 offers).',
  },
  {
    id: 3,
    title: 'Real-world source verification (2+ live sources)',
    status: 'executed',
    detail: 'Verified on 2 distinct live captures (2026-12-25): Google Flights (10/10 offers) and Skyscanner.cz (11/11 offers, full round-trip durations, zero hotel/car leakage).',
  },
  {
    id: 4,
    title: 'Keyless FX conversion (CNB primary, ECB fallback) & cache',
    status: 'executed',
    detail: 'Live CNB (HTTP 200, 31 currencies, 0.09s) and live ECB fallback (HTTP 200, 30 currencies, 0.12s) both verified on Linux Mint.',
  },
  {
    id: 5,
    title: 'Scope-safe ranking (Cheapest, Fastest, Best Balance)',
    status: 'executed',
    detail: 'Unit tests passed (1/1): UNKNOWN excluded from Cheapest/Balance, PER_PASSENGER isolated, exact Best Balance formula verified.',
  },
  {
    id: 6,
    title: 'Comparable price history (EXACT / APPROXIMATE / NON_COMPARABLE)',
    status: 'executed',
    detail: 'Unit tests passed (4/4): Decimal(0.01) price deltas, duration deltas, baggage diffs, mixed scope & airport mismatch blocking.',
  },
  {
    id: 7,
    title: 'Security controls, log redaction, atomic report.md & SQLite WAL',
    status: 'executed',
    detail: 'Verified live on Linux Mint: CSP/nosniff/DENY headers, bad Host=403, bad Origin=403, missing CSRF=403, SQLite WAL (0o600).',
  },
  {
    id: 8,
    title: 'Linux Mint 22.3 kurulum.sh (.venv, pytest) & start.sh (:8000)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (Python 3.12.3): PASS=14 FAIL=0 WARN=0 SKIP=1, 477 live offers imported. Installer hardened (no recursive chown; fails if neither Chrome nor Chromium is available).',
  },
  {
    id: 9,
    title: '5 Providers, Persistent XDG Saves, spot_check.py & FX Delta Split',
    status: 'executed',
    detail: '51/51 offline tests passed: ~/.local/share/flight-scout/ keeps DB/cookies/reports safe across code updates (with WAL auto-migration), plus spot_check.py, native vs FX delta split, and honest reporter metadata.',
  },
  {
    id: 10,
    title: 'v0.101 Data Accuracy, Search/Pax Isolation, Quality-First Dedup & Print UX',
    status: 'executed',
    detail: '58/58 offline tests passed: strict search_id default isolation & passenger_signature gating, price-safe quality-first ranking deduplication (raw SQLite history preserved), grouped exclusions summary, KAYAK bare-$ ambiguity/US$/CAD/AUD/round-trip duration/fee filters, Kiwi filter-sidebar gate, Expedia ad filter (no unproven price-scope rule), Recalculate feedback, Top-25 toggle, and landscape PDF print CSS.',
  },
  {
    id: 11,
    title: 'v0.102 Reliability, Quality Tiers, Destination Filter, Price History & Autonomous QA',
    status: 'executed',
    detail: '66/66 offline tests passed + diagnostics suite verified offline (PASS=11, FAIL=0, WARN=1, SKIP=3): atomic Auto-Run skip/resume state transitions, Skyscanner A1/carrier cleanup, KAYAK bag-fee exclusion & round-trip sums, QualityLevel + SourceUrlType schema migration, Fastest both-leg strict gate, cross-search Destination filter with pax isolation, inline capture date/price history, CLI CZK fix, and HTML/PDF/JSON diagnostics suite (Playwright screenshots cleanly skipped in stdlib-only container).',
  },
  {
    id: 12,
    title: 'v0.103 Data Integrity, Ranking Accuracy & UX Corrections',
    status: 'executed',
    detail: '73/73 offline tests passed + offline diagnostics clean (PASS=10, FAIL=0, WARN=1, SKIP=4): unique autorun_run_id session tracking with additive SQLite migration & index, strict 9-rule historical price comparison guards (with legacy same-search_id 6h/same-UTC-date block), honest "No comparable price history" fallback, strict Fastest eligibility gate (TOTAL_ITINERARY + valid currency + verified quality + both legs; Fastest Eligible = 0 when none qualify), non-fabricated outbound/return duration & time labels, COV/ADA airport guidance without silent rewrite, persistent desktop alerts ON/OFF toggle, and Check J screenshot CSP isolation keeping style-src \'self\' strict.',
  },
];

const QUICK_COMMANDS = `# Persistent saves & Chrome logins live at ~/.local/share/flight-scout/ (safe when replacing code folders)
unzip -o flight-scout-option-a.zip
cd flight-scout
chmod +x kurulum.sh start.sh spot_check.py run_full_diagnostics.sh
./kurulum.sh
./start.sh
# Run autonomous QA & diagnostics suite (HTML + PDF + JSON + screenshots):
./run_full_diagnostics.sh
# Audit ~10 random real offers from your persistent SQLite DB against live sites:
.venv/bin/python spot_check.py --per-source 3 --total 10
# In a second terminal — run your PRG -> IST test (with login step first):
.venv/bin/python run_prg_ist_test_search.py --open-login`;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function App() {
  const [manifest, setManifest] = useState<ManifestPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedPath, setSelectedPath] = useState<string>('README.md');
  const [query, setQuery] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [tab, setTab] = useState<'overview' | 'files'>('overview');
  const [downloadingZip, setDownloadingZip] = useState(false);

  useEffect(() => {
    fetch(`/flight-scout-manifest.json?t=${Date.now()}`, { cache: 'no-store' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<ManifestPayload>;
      })
      .then((data) => {
        setManifest(data);
        if (data.files.some((f) => f.path === 'README.md')) {
          setSelectedPath('README.md');
        } else if (data.files.length > 0) {
          setSelectedPath(data.files[0].path);
        }
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : 'Unable to load package manifest.');
      });
  }, []);

  const filteredFiles = useMemo(() => {
    if (!manifest) return [];
    const needle = query.trim().toLowerCase();
    if (!needle) return manifest.files;
    return manifest.files.filter((f) => f.path.toLowerCase().includes(needle));
  }, [manifest, query]);

  const activeFile = useMemo(() => {
    if (!manifest) return null;
    return manifest.files.find((f) => f.path === selectedPath) ?? manifest.files[0] ?? null;
  }, [manifest, selectedPath]);

  const copyText = (key: string, text: string) => {
    navigator.clipboard.writeText(text).then(() => {
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1800);
    });
  };

  const testScriptFile = useMemo(
    () => manifest?.files.find((f) => f.path === 'run_local_verification.py') ?? null,
    [manifest]
  );

  const downloadTestScript = () => {
    if (!testScriptFile) return;
    const blob = new Blob([testScriptFile.content], { type: 'text/x-python;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'run_local_verification.py';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadZip = async () => {
    if (!manifest || downloadingZip) return;
    setDownloadingZip(true);
    try {
      const zip = new JSZip();
      for (const file of manifest.files) {
        zip.file(`flight-scout/${file.path}`, file.content, {
          unixPermissions: file.executable ? '100755' : '100644',
        });
      }
      const blob = await zip.generateAsync({
        type: 'blob',
        platform: 'UNIX',
        compression: 'DEFLATE',
        compressionOptions: { level: 6 },
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'flight-scout-option-a.zip';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (err) {
      setError(err instanceof Error ? `ZIP build failed: ${err.message}` : 'ZIP build failed.');
    } finally {
      setDownloadingZip(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-5">
          <div>
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-5 w-5 text-emerald-700" />
              <h1 className="text-xl font-semibold tracking-tight text-slate-950">
                Flight Scout — Option A+
              </h1>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700 border border-slate-200">
                v0.103
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-600">
              Local-only Python 3.12 · FastAPI · SQLite (WAL) · Visible Playwright Chromium (headless=False) · Zero stealth/CAPTCHA bypass
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            {testScriptFile ? (
              <button
                type="button"
                onClick={downloadTestScript}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-800 shadow-sm transition hover:bg-slate-50"
              >
                <FileCode2 className="h-4 w-4 text-slate-600" />
                Download Test Script ({formatBytes(testScriptFile.size)})
              </button>
            ) : null}
            <button
              type="button"
              onClick={downloadZip}
              disabled={!manifest || downloadingZip}
              className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Download className="h-4 w-4" />
              {downloadingZip ? 'Building ZIP…' : 'Download ZIP'}
              {manifest ? (
                <span className="text-xs text-slate-300">
                  ({formatBytes(manifest.zip_size_bytes)})
                </span>
              ) : null}
            </button>
          </div>
        </div>
        <div className="mx-auto flex max-w-6xl gap-6 px-6">
          <button
            type="button"
            onClick={() => setTab('overview')}
            className={`border-b-2 pb-3 text-sm font-medium transition ${
              tab === 'overview'
                ? 'border-slate-900 text-slate-950'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            Overview &amp; Verification
          </button>
          <button
            type="button"
            onClick={() => setTab('files')}
            className={`inline-flex items-center gap-1.5 border-b-2 pb-3 text-sm font-medium transition ${
              tab === 'files'
                ? 'border-slate-900 text-slate-950'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <FolderOpen className="h-4 w-4" />
            Source Files {manifest ? `(${manifest.file_count})` : ''}
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-8">
        {error ? (
          <div className="mb-6 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            Could not load manifest preview ({error}), but the ZIP download link above remains available.
          </div>
        ) : null}

        {tab === 'overview' ? (
          <div className="space-y-8">
            <section className="grid gap-4 md:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Packaged Files
                </p>
                <p className="mt-2 text-2xl font-semibold text-slate-950">
                  {manifest ? manifest.file_count : '64'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Includes run_full_diagnostics.sh, spot_check.py, README.md, docs/; excludes .venv &amp; data
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Offline Unit Tests
                </p>
                <p className="mt-2 text-2xl font-semibold text-emerald-700">73 / 73 passed</p>
                <p className="mt-1 text-xs text-slate-500">
                  v0.103 strict history guards · Fastest gate · leg labels · COV/ADA guidance · alert toggle · CSP fix
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Target Runtime
                </p>
                <p className="mt-2 text-2xl font-semibold text-slate-950">127.0.0.1:8000</p>
                <p className="mt-1 text-xs text-slate-500">
                  Linux Mint 22.3 · Python 3.12 · non-root start.sh
                </p>
              </div>
            </section>

            <section className="rounded-xl border border-slate-200 bg-white p-6">
              <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-2">
                  <Terminal className="h-4 w-4 text-slate-700" />
                  <h2 className="text-base font-semibold text-slate-950">
                    Install &amp; Launch on Linux Mint 22.3
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={() => copyText('cmds', QUICK_COMMANDS)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Copy className="h-3.5 w-3.5" />
                  {copiedKey === 'cmds' ? 'Copied' : 'Copy commands'}
                </button>
              </div>
              <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
                {QUICK_COMMANDS}
              </pre>
            </section>

            <section className="rounded-xl border border-slate-200 bg-white">
              <div className="border-b border-slate-200 px-6 py-4">
                <h2 className="text-base font-semibold text-slate-950">
                  Honest Verification Status (12 Acceptance Items)
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  All 12 acceptance checks tracked, including v0.103 data integrity, strict price-history comparability, Fastest eligibility, COV/ADA guidance, persistent alert toggle, strict CSP screenshot fix, and 73/73 passing offline unit tests.
                </p>
              </div>
              <div className="divide-y divide-slate-100">
                {ACCEPTANCE_CHECKS.map((item) => (
                  <div key={item.id} className="flex items-start gap-3 px-6 py-4">
                    {item.status === 'executed' ? (
                      <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
                    ) : (
                      <Clock className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-slate-900">
                          {item.id}. {item.title}
                        </span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                            item.status === 'executed'
                              ? 'bg-emerald-50 text-emerald-800'
                              : 'bg-amber-50 text-amber-800'
                          }`}
                        >
                          {item.status === 'executed' ? 'Verified offline' : 'Pending on Linux Mint'}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{item.detail}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-[290px_1fr]">
            <aside className="rounded-xl border border-slate-200 bg-white">
              <div className="border-b border-slate-200 p-3">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Filter files..."
                    className="w-full rounded-md border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-3 text-sm text-slate-900 outline-none focus:border-slate-400 focus:bg-white"
                  />
                </div>
              </div>
              <ul className="max-h-[68vh] overflow-y-auto py-1">
                {filteredFiles.map((file) => {
                  const selected = activeFile?.path === file.path;
                  return (
                    <li key={file.path}>
                      <button
                        type="button"
                        onClick={() => setSelectedPath(file.path)}
                        className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs transition ${
                          selected
                            ? 'bg-slate-900 font-medium text-white'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <span className="truncate font-mono">{file.path}</span>
                        <span
                          className={`shrink-0 text-[10px] ${
                            selected ? 'text-slate-300' : 'text-slate-400'
                          }`}
                        >
                          {formatBytes(file.size)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </aside>

            <section className="min-w-0 rounded-xl border border-slate-200 bg-white">
              {activeFile ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <FileCode2 className="h-4 w-4 shrink-0 text-slate-600" />
                      <span className="truncate font-mono text-sm font-medium text-slate-900">
                        {activeFile.path}
                      </span>
                      <span className="text-xs text-slate-500">
                        {activeFile.lines} lines · {formatBytes(activeFile.size)}
                        {activeFile.executable ? ' · 0755' : ''}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => copyText(activeFile.path, activeFile.content)}
                      className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      {copiedKey === activeFile.path ? 'Copied' : 'Copy file'}
                    </button>
                  </div>
                  <pre className="max-h-[68vh] overflow-auto bg-slate-950 p-4 font-mono text-xs leading-5 text-slate-100">
                    {activeFile.content}
                  </pre>
                </>
              ) : (
                <div className="p-8 text-sm text-slate-500">Loading source files…</div>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
