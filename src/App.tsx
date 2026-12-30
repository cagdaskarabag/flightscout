import { useEffect, useMemo, useState } from 'react';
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
  {
    id: 13,
    title: 'v0.104 Correctness Stabilization (KI-001/002/003/004 & spot_check.py)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-28T21:33:56Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 80 passed, 1 warning in 10.93s; read-only DB quick_check=ok (2828 offers); Check J confirmed v0.104 badge, Kiwi unchecked by default, and 0 CSP/console errors. Real ATH→FCO & spot_check.py verified safety gates.',
  },
  {
    id: 14,
    title: 'v0.105 Real-Capture Stabilization (No New Features)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-28T22:18:32Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 86 passed, 1 warning in 13.51s; KI-006 date inputs visually unclipped in Check J; MXP→IST Google Flights 60/60 clean TOTAL_ITINERARY.',
  },
  {
    id: 15,
    title: 'v0.106 Wave 1 — Data & Decision Package (Live Mint Verified)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-29T20:13:53Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 96 passed in 11.38s; Tab 5 Data Explorer, AI Prompt, and XSS-safe HTML export verified live. Fresh PRG→IST run surfaced 0 offers on Kiwi/KAYAK/Expedia (GF parsed 44/44 cleanly) -> fixed in v0.107.',
  },
  {
    id: 16,
    title: 'v0.107 Real-Capture Parser Fix (Live Mint Verified)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-29T20:43:41Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 100 passed, 1 warning in 10.97s. PRG→IST (2 adults): 300 offers (GF 30, Kiwi 15, KAYAK 250 led by TK 7,320.04 CZK / 318 USD, Expedia 5 smashed into 1 block each). COV→GZT (1 adult): 204 offers (Expedia 4, KAYAK 200 UNKNOWN).',
  },
  {
    id: 17,
    title: 'v0.108 Real-Capture Fixes (Live Mint Verified)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-29T21:50:13Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 103 passed, 1 warning in 10.79s. PRG→IST (2 adults): 351 offers (Expedia jumped 5→45, GF 39, Kiwi 17, KAYAK 250; cheapest TK 7,274 CZK / 316 USD). AMS→BER (1 adult): 157 offers, 100 Fastest/Best Balance Verified, only 6 needs_review, GF 3,921 CZK ≈ KAYAK 172 USD == Expedia 172 USD.',
  },
  {
    id: 18,
    title: 'v0.109 AI Prompt & Shareable HTML Export Fix (Live Mint Verified)',
    status: 'executed',
    detail: 'Verified live on Linux Mint 22.3 (2026-12-29T22:21:27Z): Diagnostics A–J PASS=15, FAIL=0, WARN=0, SKIP=0; pytest 106 passed, 1 warning in 10.91s. PRG→IST: 20/25 links imported, 428 offers (Expedia reached 125 offers, up from 45 in v0.108). AI Decision Assistant prompt and Shareable HTML export confirmed working live.',
  },
  {
    id: 19,
    title: 'v0.110 JFK→LAS Parser, US Carriers, Export Formatting & Print Stabilization',
    status: 'executed',
    detail: '110/110 offline tests passed (py_compile + bash -n + node --check clean): Fixed cross-line/overlap bogus "10 CZK" price parsing in parsers.py (horizontal whitespace only, narrow NBSP \\u202f, overlapping suffix discard); added major US/North American & international carriers with country-name false-positive guards; fixed AI prompt & HTML export durations (no raw BOTH_LEGS/OUTBOUND_ONLY) and leg clock times (outbound_times_display / return_times_display); tightened @media print CSS to hide expanded raw exclusion rows and avoid 204-page PDF bloat.',
  },
];

const QUICK_COMMANDS = `# Persistent saves & Chrome logins live at ~/.local/share/flight-scout/ (safe when replacing code folders)
unzip -o flight-scout-v0.110.zip
cd flight-scout
chmod +x kurulum.sh start.sh spot_check.py run_full_diagnostics.sh
./kurulum.sh
./start.sh
# Run autonomous QA & diagnostics suite (HTML + PDF + JSON + screenshots):
./run_full_diagnostics.sh
# Audit ~10 random Cheapest-eligible real offers from your persistent SQLite DB against live sites:
.venv/bin/python spot_check.py --cheapest-eligible --per-source 3 --total 10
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
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadingZip, setDownloadingZip] = useState(false);
  const [selectedPath, setSelectedPath] = useState<string>('README.md');
  const [query, setQuery] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [tab, setTab] = useState<'overview' | 'files'>('overview');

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
    setDownloadError(null);
    setDownloadingZip(true);
    try {
      const res = await fetch(`/flight-scout-v0.110.zip?v=0.110&t=${Date.now()}`, { cache: 'no-store' });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const buf = await res.arrayBuffer();
      const head = new Uint8Array(buf.slice(0, 4));
      const isZip = buf.byteLength > 100_000 && head[0] === 0x50 && head[1] === 0x4b;
      if (!isZip) {
        throw new Error(
          `Expected valid ZIP (>100 KB, PK signature), got ${buf.byteLength} bytes (${res.headers.get('content-type') || 'unknown type'}). Open the live Dev Preview (not a stale Shared link) and retry.`
        );
      }
      const blob = new Blob([buf], { type: 'application/zip' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'flight-scout-v0.110.zip';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (err: unknown) {
      setDownloadError(err instanceof Error ? err.message : 'ZIP download failed.');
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
                v0.110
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
              disabled={downloadingZip}
              className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-60"
            >
              <Download className="h-4 w-4" />
              {downloadingZip ? 'Verifying ZIP…' : 'Download v0.110 ZIP'}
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
        {downloadError ? (
          <div className="mb-6 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-900">
            Download blocked because the server did not return a valid ZIP: {downloadError}
          </div>
        ) : null}
        {error ? (
          <div className="mb-6 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            Could not load manifest preview ({error}), but the ZIP download button above checks the real PK signature before saving.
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
                  {manifest ? manifest.file_count : '88'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Previewable text files (93 total in ZIP incl. 5 verified PNGs in docs/images/)
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Offline Unit Tests
                </p>
                <p className="mt-2 text-2xl font-semibold text-emerald-700">110 / 110 passed</p>
                <p className="mt-1 text-xs text-slate-500">
                  v0.110 · Cross-line/overlap price fix, US carriers, export durations/times &amp; compact print CSS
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
                  Honest Verification Status (19 Acceptance Items)
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  v0.109 passed live on Linux Mint (PASS=15, 106/106 pytest; PRG→IST 428 offers, AI Prompt &amp; Shareable HTML working); v0.110 fixes the 4 JFK→LAS bugs (cross-line/overlap 10 CZK parsing, US airlines, export durations &amp; leg times, and compact print CSS — 110/110 offline tests passed).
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
