import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Cpu,
  Database,
  HardDrive,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { useToast } from '../context/ToastContext';
import { api } from '../lib/api';
import { formatBytes } from '../lib/utils';
import { AdminDiagnostics } from '../types';

export const DiagnosticsPage: React.FC = () => {
  const { showToast } = useToast();
  const [data, setData] = useState<AdminDiagnostics | null>(null);
  const [loading, setLoading] = useState(true);
  const [backingUp, setBackingUp] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getAdminDiagnostics()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load diagnostics'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleBackup = async () => {
    setBackingUp(true);
    try {
      const res = await api.triggerDatabaseBackup();
      showToast(`Backup created: ${res.filename} (${formatBytes(res.sizeBytes)})`, 'success');
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Backup failed', 'error');
    } finally {
      setBackingUp(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-20 text-sm text-[#737D8C]">
        <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" /> Loading developer diagnostics…
      </div>
    );
  }

  if (error || !data) {
    return (
      <div role="alert" className="max-w-xl mx-auto mt-10 rounded-xl border border-[#ECC8CB] bg-[#FDF2F3] p-6 space-y-3">
        <div className="flex items-center gap-2 text-[#9B3B42] font-semibold">
          <ShieldAlert className="w-5 h-5" />
          <span>Administrator Access Required</span>
        </div>
        <p className="text-sm text-[#9B3B42]">{error || 'Diagnostics unavailable.'}</p>
        <Button size="sm" variant="outline" onClick={load}>
          Retry
        </Button>
      </div>
    );
  }

  const totalFailed =
    data.failedJobs.reviewJobs.length +
    data.failedJobs.comparisonJobs.length +
    data.failedJobs.gapReports.length +
    data.failedJobs.failedPapers.length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 border-b border-[#E3E7ED] pb-5">
        <div>
          <p className="text-xs font-mono uppercase tracking-wider text-[#35415A] font-medium mb-1">
            Protected Admin Telemetry
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">
            Developer Diagnostics
          </h1>
          <p className="text-sm text-[#737D8C] mt-1">
            Live model readiness, latency metrics, hardware telemetry, failed job logs, and database backups. No API keys or private contents are shown.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" leftIcon={<RefreshCw className="w-3.5 h-3.5" />} onClick={load}>
            Refresh
          </Button>
          <Button
            variant="primary"
            size="sm"
            isLoading={backingUp}
            leftIcon={<HardDrive className="w-3.5 h-3.5" />}
            onClick={handleBackup}
          >
            Create SQLite Backup
          </Button>
        </div>
      </div>

      {/* Model Readiness Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono uppercase text-[#737D8C]">Qwen Engine</span>
            <Badge variant={data.models.qwen.available ? 'success' : 'danger'}>
              {data.models.qwen.loaded ? 'Loaded' : data.models.qwen.available ? 'Ready' : 'Unavailable'}
            </Badge>
          </div>
          <div className="text-xs font-medium text-[#202735] truncate">{data.models.qwen.baseModel}</div>
          <div className="text-[11px] text-[#737D8C]">
            Init: {data.runtime.initTimesMs.qwen_lora ? `${data.runtime.initTimesMs.qwen_lora} ms` : 'Unloaded (lazy)'}
          </div>
        </Card>

        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono uppercase text-[#737D8C]">LoRA Adapter</span>
            <Badge variant={data.models.loraAdapter.weightsPresent ? 'success' : 'warning'}>
              {data.models.loraAdapter.weightsPresent ? 'Weights OK' : 'Missing'}
            </Badge>
          </div>
          <div className="text-xs font-medium text-[#202735]">PaperPilot Adapter</div>
          <div className="text-[11px] text-[#737D8C]">
            Directory: {data.models.loraAdapter.configured ? 'Configured' : 'Missing'}
          </div>
        </Card>

        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono uppercase text-[#737D8C]">MiniLM Embeddings</span>
            <Badge variant={data.models.minilm.loaded ? 'success' : 'neutral'}>
              {data.models.minilm.loaded ? 'Warm' : data.models.minilm.backend}
            </Badge>
          </div>
          <div className="text-xs font-medium text-[#202735] truncate">{data.models.minilm.modelName}</div>
          <div className="text-[11px] text-[#737D8C]">
            Init: {data.runtime.initTimesMs.minilm ? `${data.runtime.initTimesMs.minilm} ms` : 'Pending warmup'}
          </div>
        </Card>

        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono uppercase text-[#737D8C]">Gemini Mentor</span>
            <Badge variant={data.models.gemini.configured ? 'success' : 'danger'}>
              {data.models.gemini.configured ? 'Configured' : 'No key'}
            </Badge>
          </div>
          <div className="text-xs font-medium text-[#202735] truncate">{data.models.gemini.primaryModel}</div>
          <div className="text-[11px] text-[#737D8C] truncate">
            Fallback: {data.models.gemini.fallbackModel || 'None'}
          </div>
        </Card>
      </div>

      {/* Host System & Database */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="space-y-3">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-[#35415A]" />
            <h2 className="text-base font-semibold font-serif text-[#202735]">System Telemetry</h2>
          </div>
          <dl className="grid grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED]">
              <dt className="text-[#737D8C]">Platform / Python</dt>
              <dd className="font-mono font-semibold text-[#202735] mt-0.5">
                {data.system.platform} · {data.system.pythonVersion}
              </dd>
            </div>
            <div className="p-3 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED]">
              <dt className="text-[#737D8C]">CPU Cores / Usage</dt>
              <dd className="font-mono font-semibold text-[#202735] mt-0.5">
                {data.system.cpuCount} cores {data.system.cpuPercent !== null ? `(${data.system.cpuPercent}%)` : ''}
              </dd>
            </div>
            <div className="p-3 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED]">
              <dt className="text-[#737D8C]">System RAM</dt>
              <dd className="font-mono font-semibold text-[#202735] mt-0.5">
                {data.system.ramTotalMb
                  ? `${Math.round((data.system.ramUsedMb || 0) / 1024 * 10) / 10} / ${Math.round(data.system.ramTotalMb / 1024 * 10) / 10} GB (${data.system.ramPercent}%)`
                  : 'Unavailable'}
              </dd>
            </div>
            <div className="p-3 rounded-lg bg-[#F5F6F8] border border-[#E3E7ED]">
              <dt className="text-[#737D8C]">GPU Accelerator</dt>
              <dd className="font-mono font-semibold text-[#202735] mt-0.5 truncate">
                {data.system.gpuAvailable ? data.system.gpuName || 'CUDA' : 'CPU mode'}
              </dd>
            </div>
          </dl>
        </Card>

        <Card className="space-y-3">
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-[#35415A]" />
            <h2 className="text-base font-semibold font-serif text-[#202735]">Database &amp; Recent Backups</h2>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(data.database.counts).map(([k, v]) => (
              <Badge key={k} variant="neutral" className="font-mono">
                {k}: {v}
              </Badge>
            ))}
          </div>
          <div className="space-y-1.5 pt-2">
            <span className="text-[11px] font-mono uppercase tracking-wider text-[#737D8C]">SQLite Snapshots</span>
            {data.database.recentBackups.length === 0 ? (
              <p className="text-xs text-[#737D8C]">No manual or automated backups created yet.</p>
            ) : (
              <ul className="space-y-1 text-xs font-mono text-[#202735]">
                {data.database.recentBackups.map((b) => (
                  <li key={b.filename} className="flex items-center justify-between px-2.5 py-1.5 rounded bg-[#F5F6F8] border border-[#E3E7ED]">
                    <span>{b.filename}</span>
                    <span className="text-[#737D8C]">{formatBytes(b.sizeBytes)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Card>
      </div>

      {/* Recorded Runtime Latencies */}
      <Card className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-[#35415A]" />
            <h2 className="text-base font-semibold font-serif text-[#202735]">Recorded Operation Latencies</h2>
          </div>
          <span className="text-xs font-mono text-[#737D8C]">Process uptime: {data.runtime.uptimeSeconds}s</span>
        </div>
        {Object.keys(data.runtime.latencies).length === 0 ? (
          <p className="text-xs text-[#737D8C]">No inference or retrieval calls recorded yet in this process.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E3E7ED] text-[#737D8C] font-mono">
                  <th className="py-2 pr-4">Operation</th>
                  <th className="py-2 pr-4">Samples</th>
                  <th className="py-2 pr-4">Avg (ms)</th>
                  <th className="py-2 pr-4">Last (ms)</th>
                  <th className="py-2 pr-4">Min / Max (ms)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E3E7ED]">
                {Object.entries(data.runtime.latencies).map(([op, stats]) => (
                  <tr key={op}>
                    <td className="py-2 pr-4 font-mono font-semibold text-[#202735]">{op}</td>
                    <td className="py-2 pr-4 font-mono">{stats.count}</td>
                    <td className="py-2 pr-4 font-mono">{stats.avgMs}</td>
                    <td className="py-2 pr-4 font-mono">{stats.lastMs}</td>
                    <td className="py-2 pr-4 font-mono text-[#737D8C]">
                      {stats.minMs} / {stats.maxMs}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Failed Jobs */}
      <Card className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            {totalFailed === 0 ? (
              <CheckCircle2 className="w-4 h-4 text-[#3E6B47]" />
            ) : (
              <AlertCircle className="w-4 h-4 text-[#9B3B42]" />
            )}
            <h2 className="text-base font-semibold font-serif text-[#202735]">Failed Background Jobs &amp; Papers</h2>
          </div>
          <Badge variant={totalFailed === 0 ? 'success' : 'danger'}>{totalFailed} failures</Badge>
        </div>
        {totalFailed === 0 ? (
          <p className="text-xs text-[#737D8C]">No failed background jobs or document processing errors recorded.</p>
        ) : (
          <div className="space-y-2 text-xs">
            {[...data.failedJobs.reviewJobs, ...data.failedJobs.comparisonJobs, ...data.failedJobs.gapReports].map(
              (j, i) => (
                <div key={i} className="p-2.5 rounded-lg bg-[#FDF2F3] border border-[#ECC8CB] text-[#9B3B42] font-mono">
                  {String(j.id)} · {String(j.error || j.stage || 'Failed')}
                </div>
              ),
            )}
            {data.failedJobs.failedPapers.map((fp, i) => (
              <div key={i} className="p-2.5 rounded-lg bg-[#FDF2F3] border border-[#ECC8CB] text-[#9B3B42] font-mono">
                Paper {String(fp.id)} · {String(fp.processing_error || 'Processing failed')}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
};
