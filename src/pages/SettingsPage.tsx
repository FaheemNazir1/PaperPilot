import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, CheckCircle2, AlertCircle, Activity } from 'lucide-react';
import { Button } from '../components/common/Button';
import { Badge } from '../components/common/Badge';
import { Card } from '../components/common/Card';
import { MAX_UPLOAD_MB, api } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useLibrary } from '../contexts/LibraryContext';
import { useToast } from '../context/ToastContext';
import { HealthStatus } from '../types';

const Row: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1 py-3.5">
    <dt className="text-sm text-[#737D8C]">{label}</dt>
    <dd className="text-sm text-[#202735] font-medium break-all sm:text-right">{children}</dd>
  </div>
);

export const SettingsPage: React.FC = () => {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { currentUser, userProfile, signOut } = useAuth();
  const { count } = useLibrary();
  const [health, setHealth] = useState<HealthStatus | null>(null);

  useEffect(() => {
    api.getHealth().then(setHealth).catch(() => setHealth(null));
  }, []);

  const handleSignOut = async () => {
    try {
      await signOut();
      navigate('/login');
    } catch {
      showToast('Error signing out', 'error');
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl sm:text-3xl font-semibold font-serif tracking-tight text-[#202735]">Settings</h1>
        <p className="text-sm text-[#737D8C] mt-1">Account profile, library limits, and active AI backend capabilities.</p>
      </div>

      <Card>
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#35415A] mb-2">Account</h2>
        <dl className="divide-y divide-[#E3E7ED]">
          <Row label="Name">{userProfile?.name || currentUser?.displayName || '—'}</Row>
          <Row label="Email">{currentUser?.email || '—'}</Row>
          {userProfile?.username && <Row label="Username">@{userProfile.username}</Row>}
          <Row label="Sign-in method">
            {currentUser?.providerData?.some((p) => p.providerId === 'google.com')
              ? 'Google (Firebase Authentication)'
              : 'Email / Password (Firebase Authentication)'}
          </Row>
        </dl>
      </Card>

      <Card>
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#35415A] mb-2">Library &amp; Ingestion</h2>
        <dl className="divide-y divide-[#E3E7ED]">
          <Row label="Papers in My Research Papers">{count ?? '—'}</Row>
          <Row label="Maximum upload size">{MAX_UPLOAD_MB} MB per PDF</Row>
          <Row label="Duplicate detection">SHA-256 content hash per user</Row>
        </dl>
      </Card>

      <Card>
        <h2 className="text-xs font-mono uppercase tracking-wider text-[#35415A] mb-2">AI &amp; Retrieval Pipeline</h2>
        {health ? (
          <dl className="divide-y divide-[#E3E7ED]">
            <Row label="API Status">
              <Badge variant="success">
                <CheckCircle2 className="w-3 h-3" /> Online
              </Badge>
            </Row>
            <Row label="Primary Generation Engine (Summary, Review, Compare, Gaps)">
              {health.features.qwenEngine?.modelAvailable ? (
                <Badge variant="success">Qwen2.5-0.5B-Instruct + PaperPilot LoRA Ready</Badge>
              ) : (
                <Badge variant="warning">Qwen + LoRA adapter/base unavailable</Badge>
              )}
            </Row>
            <Row label="Research Mentor Chatbot Engine (Q&A Only)">
              {health.features.researchMentor.geminiKeyConfigured ? (
                <Badge variant="success">Gemini Flash Configured</Badge>
              ) : (
                <Badge variant="warning">API key missing</Badge>
              )}
            </Row>
            <Row label="Semantic Embedding Backend">
              <span className="font-mono text-xs">{health.features.researchMentor.embeddingBackend}</span>
            </Row>
            <Row label="Persistent Storage">
              {health.features.persistentStorage ? 'Configured (PAPERPILOT_DATA_DIR)' : 'Local workspace storage'}
            </Row>
          </dl>
        ) : (
          <div className="flex items-center gap-2 text-xs text-[#737D8C] py-2">
            <AlertCircle className="w-4 h-4" /> Backend health status unavailable.
          </div>
        )}
      </Card>

      <Card>
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[#202735]">Developer Diagnostics</h2>
            <p className="text-xs text-[#737D8C] mt-0.5">
              Inspect model initialization status, average inference latency, system utilization, failed jobs, and database backups.
            </p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<Activity className="w-4 h-4" />}
            onClick={() => navigate('/diagnostics')}
          >
            Open Diagnostics
          </Button>
        </div>
      </Card>

      <div>
        <Button variant="danger" size="md" leftIcon={<LogOut className="w-4 h-4" />} onClick={handleSignOut}>
          Sign out
        </Button>
      </div>
    </div>
  );
};
