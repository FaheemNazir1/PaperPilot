import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Bot,
  CheckCircle2,
  Eye,
  EyeOff,
  Feather,
  FileText,
  GitCompare,
  KeyRound,
  Loader2,
  Mail,
  ShieldCheck,
  Sparkles,
  User as UserIcon,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../context/ToastContext';
import { api, getStoredGuestToken } from '../lib/api';
import { friendlyAuthError } from '../lib/authErrors';

export type AuthMode = 'signin' | 'signup' | 'reset';

interface LoginPageProps {
  initialMode?: AuthMode;
}

const USERNAME_PATTERN = /^[a-zA-Z0-9_.-]{3,30}$/;

export const LoginPage: React.FC<LoginPageProps> = ({ initialMode }) => {
  const {
    currentUser,
    signInWithGoogle,
    signInWithIdentifier,
    signUpWithEmail,
    sendPasswordReset,
    isConfigured,
  } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();

  const resolvedInitial: AuthMode =
    initialMode ||
    (location.pathname === '/register'
      ? 'signup'
      : location.pathname === '/forgot-password'
        ? 'reset'
        : 'signin');

  const [mode, setMode] = useState<AuthMode>(resolvedInitial);
  const [fullName, setFullName] = useState('');
  const [identifier, setIdentifier] = useState('');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [usernameHint, setUsernameHint] = useState<string | null>(null);
  const [usernameAvailable, setUsernameAvailable] = useState<boolean | null>(null);
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [googleLoading, setGoogleLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const hasGuestPaper = Boolean(getStoredGuestToken());
  const fromGuest = searchParams.get('fromGuest') === '1' && hasGuestPaper;
  const [importGuestConsent, setImportGuestConsent] = useState<boolean>(() => {
    try {
      return typeof sessionStorage !== 'undefined' && sessionStorage.getItem('pp_guest_import_consent') === '1';
    } catch {
      return false;
    }
  });

  const fromLocation = (location.state as { from?: { pathname: string } })?.from?.pathname || '/dashboard';

  useEffect(() => {
    setMode(resolvedInitial);
    setErrorMessage(null);
    setSuccessMessage(null);
  }, [resolvedInitial]);

  useEffect(() => {
    if (!currentUser) return;
    let active = true;
    const finishRedirect = async () => {
      if (hasGuestPaper && importGuestConsent) {
        try {
          const imported = await api.migrateGuestToAccount(true);
          try {
            sessionStorage.removeItem('pp_guest_import_consent');
          } catch {
            /* ignore */
          }
          if (active) {
            showToast(
              imported.alreadyExisted
                ? 'Your guest paper is already in your library.'
                : 'Guest paper and summary imported to your Research Library!',
              'success',
            );
            navigate(`/papers?paper=${encodeURIComponent(imported.paperId)}`, { replace: true });
            return;
          }
        } catch {
          // Non-blocking: fall through to regular workspace route
        }
      }
      if (active) {
        navigate(fromLocation, { replace: true });
      }
    };
    void finishRedirect();
    return () => {
      active = false;
    };
  }, [currentUser, fromLocation, hasGuestPaper, importGuestConsent, navigate, showToast]);

  const checkUsername = async (raw: string) => {
    const clean = raw.trim();
    if (!clean) {
      setUsernameHint(null);
      setUsernameAvailable(null);
      return;
    }
    if (!USERNAME_PATTERN.test(clean)) {
      setUsernameAvailable(false);
      setUsernameHint('Use 3–30 characters: letters, numbers, ".", "_", or "-".');
      return;
    }
    try {
      const res = await api.checkUsernameAvailable(clean);
      setUsernameAvailable(res.available);
      setUsernameHint(res.available ? 'Username is available.' : res.message || 'This username is already taken.');
    } catch {
      setUsernameHint(null);
      setUsernameAvailable(null);
    }
  };

  const handleToggleConsent = (checked: boolean) => {
    setImportGuestConsent(checked);
    try {
      if (checked) sessionStorage.setItem('pp_guest_import_consent', '1');
      else sessionStorage.removeItem('pp_guest_import_consent');
    } catch {
      /* ignore */
    }
  };

  const handleSignInSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (!identifier.trim()) {
      setErrorMessage('Please enter your email address or username.');
      return;
    }
    if (!password) {
      setErrorMessage('Please enter your password.');
      return;
    }

    setSubmitting(true);
    try {
      await signInWithIdentifier(identifier, password);
      showToast('Signed in to PaperPilot', 'success');
    } catch (err) {
      setErrorMessage(friendlyAuthError(err, 'Invalid credentials. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignUpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (fullName.trim().length < 2) {
      setErrorMessage('Please enter your full name (at least 2 characters).');
      return;
    }
    if (!email.trim() || !email.includes('@')) {
      setErrorMessage('Please enter a valid email address.');
      return;
    }
    if (username.trim() && !USERNAME_PATTERN.test(username.trim())) {
      setErrorMessage('Username must be 3–30 characters using letters, numbers, ".", "_", or "-".');
      return;
    }
    if (password.length < 6) {
      setErrorMessage('Password must be at least 6 characters long.');
      return;
    }
    if (password !== confirmPassword) {
      setErrorMessage('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      await signUpWithEmail(fullName, email, password, username.trim() || undefined);
      showToast('Welcome to PaperPilot! Account created.', 'success');
    } catch (err) {
      setErrorMessage(friendlyAuthError(err, 'Could not create your account. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (!email.trim() || !email.includes('@')) {
      setErrorMessage('Enter the email address registered with your account.');
      return;
    }

    setSubmitting(true);
    try {
      await sendPasswordReset(email);
      setSuccessMessage(
        `Password reset instructions have been sent to ${email.trim()}. Check your inbox (and spam folder) to continue.`,
      );
      showToast('Password reset email sent', 'success');
    } catch (err) {
      setErrorMessage(friendlyAuthError(err, 'Could not send reset email. Please verify your address.'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setErrorMessage(null);
    setSuccessMessage(null);
    setGoogleLoading(true);
    try {
      await signInWithGoogle();
      showToast('Signed in with Google', 'success');
    } catch (err) {
      setErrorMessage(friendlyAuthError(err));
    } finally {
      setGoogleLoading(false);
    }
  };

  const switchMode = (next: AuthMode) => {
    setMode(next);
    setErrorMessage(null);
    setSuccessMessage(null);
    if (next === 'reset' && identifier.includes('@') && !email) {
      setEmail(identifier);
    }
  };

  return (
    <div className="min-h-screen w-full bg-[#F5F6F8] text-[#202735] flex flex-col">
      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12 min-h-[calc(100vh-3.25rem)]">
        {/* Left Column — Product Introduction (Midnight Navy / Slate Blue) */}
        <section className="lg:col-span-6 xl:col-span-6 bg-[#202735] text-white px-6 py-10 sm:px-10 lg:px-14 lg:py-12 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-[#35415A]">
          <div>
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-[#B6D894] flex items-center justify-center text-[#202735] shrink-0">
                  <Feather className="w-5 h-5" />
                </div>
                <div>
                  <span className="font-serif font-semibold text-base tracking-tight text-white block">
                    PaperPilot
                  </span>
                  <span className="text-[11px] font-mono text-[#B6D894] tracking-wider uppercase block">
                    Academic Research Platform
                  </span>
                </div>
              </div>

              <Link
                to="/guest"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#35415A] bg-[#35415A]/60 hover:bg-[#35415A] px-3 py-1.5 text-xs font-medium text-[#E0F8C7] transition-colors"
              >
                <span>Try free summary</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>

            <div className="mt-10 lg:mt-14 max-w-xl">
              <div className="inline-flex items-center gap-2 rounded-full border border-[#35415A] bg-[#35415A]/50 px-3 py-1 text-[11px] font-mono text-[#E0F8C7] mb-5">
                <span className="w-1.5 h-1.5 rounded-full bg-[#B6D894]" />
                <span>Evidence-grounded NLP · Zero fabricated citations</span>
              </div>

              <h1 className="text-3xl sm:text-4xl font-serif font-semibold tracking-tight text-white leading-[1.18]">
                Your research. Organized. Understood. Connected.
              </h1>

              <p className="mt-4 text-sm sm:text-base text-[#C7D0DE] leading-relaxed">
                PaperPilot transforms dense scientific PDFs into structured 12-section summaries, cross-paper literature reviews, comparative evidence matrices, and verified answers grounded in exact page references.
              </p>

              {/* Feature highlights */}
              <div className="mt-8 grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div className="rounded-lg border border-[#35415A] bg-[#262F40] p-3.5 flex items-start gap-3">
                  <Sparkles className="w-4 h-4 text-[#B6D894] shrink-0 mt-0.5" />
                  <div>
                    <div className="text-xs font-semibold text-white">AI-powered paper summarization</div>
                    <p className="text-[11px] text-[#B7C1D1] mt-0.5">
                      Hierarchical 12-section breakdown with page citations.
                    </p>
                  </div>
                </div>

                <div className="rounded-lg border border-[#35415A] bg-[#262F40] p-3.5 flex items-start gap-3">
                  <BookOpen className="w-4 h-4 text-[#B6D894] shrink-0 mt-0.5" />
                  <div>
                    <div className="text-xs font-semibold text-white">Multi-paper literature review</div>
                    <p className="text-[11px] text-[#B7C1D1] mt-0.5">
                      Traceable academic synthesis across selected studies.
                    </p>
                  </div>
                </div>

                <div className="rounded-lg border border-[#35415A] bg-[#262F40] p-3.5 flex items-start gap-3">
                  <GitCompare className="w-4 h-4 text-[#B6D894] shrink-0 mt-0.5" />
                  <div>
                    <div className="text-xs font-semibold text-white">Research comparison &amp; gap discovery</div>
                    <p className="text-[11px] text-[#B7C1D1] mt-0.5">
                      14-dimension matrices separating documented facts from gaps.
                    </p>
                  </div>
                </div>

                <div className="rounded-lg border border-[#35415A] bg-[#262F40] p-3.5 flex items-start gap-3">
                  <Bot className="w-4 h-4 text-[#B6D894] shrink-0 mt-0.5" />
                  <div>
                    <div className="text-xs font-semibold text-white">Evidence-grounded Research Mentor</div>
                    <p className="text-[11px] text-[#B7C1D1] mt-0.5">
                      Semantic retrieval + clickable source page references.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Subtle connected papers architecture preview */}
          <div className="mt-10 hidden sm:block">
            <div className="rounded-xl border border-[#35415A] bg-[#19202C] p-4 max-w-xl">
              <div className="flex items-center justify-between text-[11px] font-mono text-[#9AA5B6] mb-3">
                <span>WORKSPACE EVIDENCE PIPELINE</span>
                <span className="text-[#B6D894]">VERIFIED GROUNDING</span>
              </div>
              <div className="grid grid-cols-3 gap-2.5 items-center text-xs">
                <div className="space-y-2">
                  <div className="rounded-lg border border-[#35415A] bg-[#202735] p-2.5 flex items-center gap-2">
                    <FileText className="w-3.5 h-3.5 text-[#B6D894] shrink-0" />
                    <div className="min-w-0">
                      <div className="text-[11px] font-medium text-white truncate">Paper [1]</div>
                      <div className="text-[10px] text-[#9AA5B6]">p. 1–12 indexed</div>
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#35415A] bg-[#202735] p-2.5 flex items-center gap-2">
                    <FileText className="w-3.5 h-3.5 text-[#E0F8C7] shrink-0" />
                    <div className="min-w-0">
                      <div className="text-[11px] font-medium text-white truncate">Paper [2]</div>
                      <div className="text-[10px] text-[#9AA5B6]">p. 1–9 indexed</div>
                    </div>
                  </div>
                </div>

                <div className="rounded-lg border border-[#35415A] bg-[#262F40] p-3 text-center">
                  <div className="text-[10px] font-mono uppercase tracking-wider text-[#E0F8C7]">MiniLM + Qwen LoRA</div>
                  <div className="text-[11px] font-semibold text-white mt-1">Synthesis &amp; Checks</div>
                  <div className="mt-1.5 inline-flex items-center gap-1 rounded bg-[#202735] px-2 py-0.5 text-[10px] font-mono text-[#B6D894]">
                    <CheckCircle2 className="w-2.5 h-2.5" /> Numeric check
                  </div>
                </div>

                <div className="rounded-lg border border-[#B6D894]/40 bg-[#E0F8C7]/10 p-3">
                  <div className="text-[11px] font-semibold text-white">Verified Output</div>
                  <div className="mt-1 space-y-1 text-[10px] text-[#C7D0DE]">
                    <div className="truncate">• Overview &amp; Method</div>
                    <div className="truncate">• Comparison Matrix</div>
                    <div className="truncate text-[#B6D894]">• Cited [1] p. 4</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Right Column — Authentication Card */}
        <section className="lg:col-span-6 xl:col-span-6 px-4 py-8 sm:px-8 flex items-center justify-center">
          <div className="w-full max-w-md bg-white border border-[#E3E7ED] rounded-xl p-6 sm:p-8 shadow-elevated">
            <div className="mb-5">
              <h2 className="text-xl sm:text-2xl font-serif font-semibold text-[#202735]">
                {mode === 'signin'
                  ? 'Welcome back'
                  : mode === 'signup'
                    ? 'Create your account'
                    : 'Reset your password'}
              </h2>
              <p className="text-xs sm:text-sm text-[#737D8C] mt-1">
                {mode === 'signin'
                  ? 'Sign in to access your private research library and saved reviews.'
                  : mode === 'signup'
                    ? 'Start organizing papers, literature reviews, and grounded insights.'
                    : 'Enter your registered email to receive a password reset link.'}
              </p>
            </div>

            {mode !== 'reset' && (
              <div
                role="tablist"
                aria-label="Authentication mode"
                className="grid grid-cols-2 rounded-lg bg-[#F5F6F8] p-1 border border-[#E3E7ED] mb-5"
              >
                <button
                  role="tab"
                  type="button"
                  aria-selected={mode === 'signin'}
                  onClick={() => switchMode('signin')}
                  className={`py-2 rounded-md text-xs font-semibold transition-all cursor-pointer ${
                    mode === 'signin'
                      ? 'bg-[#202735] text-white shadow-soft'
                      : 'text-[#737D8C] hover:text-[#202735]'
                  }`}
                >
                  Sign in
                </button>
                <button
                  role="tab"
                  type="button"
                  aria-selected={mode === 'signup'}
                  onClick={() => switchMode('signup')}
                  className={`py-2 rounded-md text-xs font-semibold transition-all cursor-pointer ${
                    mode === 'signup'
                      ? 'bg-[#202735] text-white shadow-soft'
                      : 'text-[#737D8C] hover:text-[#202735]'
                  }`}
                >
                  Create account
                </button>
              </div>
            )}

            {!isConfigured && (
              <div className="mb-4 p-3 rounded-lg bg-[#FBF4E4] border border-[#E7D4A6] text-[#7D5817] text-xs flex items-start gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold block">Firebase Credentials Required</span>
                  <span>
                    Configure <code className="bg-white/80 px-1 rounded font-mono">VITE_FIREBASE_*</code> in{' '}
                    <code className="bg-white/80 px-1 rounded font-mono">.env.local</code>, or try the free guest trial below.
                  </span>
                </div>
              </div>
            )}

            {fromGuest && (
              <div className="mb-4 p-3 rounded-lg bg-[#E0F8C7]/60 border border-[#B6D894] text-xs text-[#202735]">
                <label className="flex items-start gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={importGuestConsent}
                    onChange={(e) => handleToggleConsent(e.target.checked)}
                    className="mt-0.5 rounded border-[#35415A] text-[#202735] focus:ring-[#B6D894]"
                  />
                  <span>
                    <strong>Import my completed guest paper &amp; summary</strong> into my Research Library after signing in.
                  </span>
                </label>
              </div>
            )}

            {errorMessage && (
              <div
                role="alert"
                className="mb-4 p-3 rounded-lg bg-[#FDF2F3] border border-[#ECC8CB] text-[#9B3B42] text-xs flex items-start gap-2"
              >
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{errorMessage}</span>
              </div>
            )}

            {successMessage && (
              <div
                role="status"
                className="mb-4 p-3 rounded-lg bg-[#E0F8C7]/70 border border-[#B6D894] text-[#202735] text-xs flex items-start gap-2"
              >
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-[#3E6B47]" />
                <span>{successMessage}</span>
              </div>
            )}

            {mode === 'signin' && (
              <form onSubmit={handleSignInSubmit} className="space-y-3.5" noValidate>
                <div>
                  <label htmlFor="auth-identifier" className="block text-xs font-medium text-[#202735] mb-1">
                    Email address or username
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      id="auth-identifier"
                      type="text"
                      autoComplete="username"
                      value={identifier}
                      onChange={(e) => setIdentifier(e.target.value)}
                      placeholder="name@university.edu or username"
                      className="w-full h-10 pl-9 pr-3 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                      required
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label htmlFor="auth-password" className="block text-xs font-medium text-[#202735]">
                      Password
                    </label>
                    <button
                      type="button"
                      onClick={() => switchMode('reset')}
                      className="text-xs font-medium text-[#35415A] hover:text-[#202735] hover:underline cursor-pointer"
                    >
                      Forgot password?
                    </button>
                  </div>
                  <div className="relative">
                    <KeyRound className="w-4 h-4 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      id="auth-password"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      className="w-full h-10 pl-9 pr-10 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((prev) => !prev)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#737D8C] hover:text-[#202735] p-1 cursor-pointer"
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting || googleLoading}
                  className="w-full h-10 rounded-lg bg-[#B6D894] hover:bg-[#A6CD80] active:bg-[#99C272] text-[#202735] font-semibold text-sm border border-[#9CC278] transition-all flex items-center justify-center gap-2 disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
                >
                  {submitting ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Signing in…</span>
                    </>
                  ) : (
                    <span>Sign in</span>
                  )}
                </button>
              </form>
            )}

            {mode === 'signup' && (
              <form onSubmit={handleSignUpSubmit} className="space-y-3" noValidate>
                <div>
                  <label htmlFor="signup-name" className="block text-xs font-medium text-[#202735] mb-1">
                    Full name
                  </label>
                  <div className="relative">
                    <UserIcon className="w-4 h-4 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      id="signup-name"
                      type="text"
                      autoComplete="name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="Dr. Ada Lovelace"
                      className="w-full h-10 pl-9 pr-3 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                      required
                    />
                  </div>
                </div>

                <div>
                  <label htmlFor="signup-email" className="block text-xs font-medium text-[#202735] mb-1">
                    Email address
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      id="signup-email"
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="name@university.edu"
                      className="w-full h-10 pl-9 pr-3 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                      required
                    />
                  </div>
                </div>

                <div>
                  <label htmlFor="signup-username" className="block text-xs font-medium text-[#202735] mb-1">
                    Username <span className="text-[#737D8C] font-normal">(optional, enables username login)</span>
                  </label>
                  <input
                    id="signup-username"
                    type="text"
                    autoComplete="username"
                    value={username}
                    onChange={(e) => {
                      setUsername(e.target.value);
                      setUsernameHint(null);
                      setUsernameAvailable(null);
                    }}
                    onBlur={(e) => void checkUsername(e.target.value)}
                    placeholder="ada_lovelace"
                    className="w-full h-10 px-3 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                  />
                  {usernameHint && (
                    <p
                      className={`mt-1 text-[11px] ${
                        usernameAvailable ? 'text-[#3E6B47]' : 'text-[#9B3B42]'
                      }`}
                    >
                      {usernameHint}
                    </p>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="signup-password" className="block text-xs font-medium text-[#202735] mb-1">
                      Password
                    </label>
                    <div className="relative">
                      <input
                        id="signup-password"
                        type={showPassword ? 'text' : 'password'}
                        autoComplete="new-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Min. 6 characters"
                        className="w-full h-10 pl-3 pr-9 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                        required
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((prev) => !prev)}
                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                        className="absolute right-2 top-1/2 -translate-y-1/2 text-[#737D8C] hover:text-[#202735] p-1 cursor-pointer"
                      >
                        {showPassword ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                      </button>
                    </div>
                  </div>

                  <div>
                    <label htmlFor="signup-confirm" className="block text-xs font-medium text-[#202735] mb-1">
                      Confirm password
                    </label>
                    <div className="relative">
                      <input
                        id="signup-confirm"
                        type={showConfirmPassword ? 'text' : 'password'}
                        autoComplete="new-password"
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="Repeat password"
                        className="w-full h-10 pl-3 pr-9 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                        required
                      />
                      <button
                        type="button"
                        onClick={() => setShowConfirmPassword((prev) => !prev)}
                        aria-label={showConfirmPassword ? 'Hide confirm password' : 'Show confirm password'}
                        className="absolute right-2 top-1/2 -translate-y-1/2 text-[#737D8C] hover:text-[#202735] p-1 cursor-pointer"
                      >
                        {showConfirmPassword ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                      </button>
                    </div>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting || googleLoading}
                  className="w-full h-10 rounded-lg bg-[#B6D894] hover:bg-[#A6CD80] active:bg-[#99C272] text-[#202735] font-semibold text-sm border border-[#9CC278] transition-all flex items-center justify-center gap-2 disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
                >
                  {submitting ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Creating account…</span>
                    </>
                  ) : (
                    <span>Create account</span>
                  )}
                </button>
              </form>
            )}

            {mode === 'reset' && (
              <form onSubmit={handleResetSubmit} className="space-y-4" noValidate>
                <div>
                  <label htmlFor="reset-email" className="block text-xs font-medium text-[#202735] mb-1">
                    Registered email address
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-[#737D8C] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      id="reset-email"
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="name@university.edu"
                      className="w-full h-10 pl-9 pr-3 rounded-lg border border-[#E3E7ED] bg-white text-sm text-[#202735] placeholder:text-[#9AA5B6] focus:border-[#35415A] focus:outline-none focus:ring-2 focus:ring-[#B6D894]"
                      required
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full h-10 rounded-lg bg-[#B6D894] hover:bg-[#A6CD80] text-[#202735] font-semibold text-sm border border-[#9CC278] transition-all flex items-center justify-center gap-2 disabled:opacity-60 cursor-pointer"
                >
                  {submitting ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Sending reset link…</span>
                    </>
                  ) : (
                    <span>Send password reset link</span>
                  )}
                </button>

                <div className="text-center">
                  <button
                    type="button"
                    onClick={() => switchMode('signin')}
                    className="text-xs font-medium text-[#35415A] hover:text-[#202735] hover:underline cursor-pointer"
                  >
                    Back to sign in
                  </button>
                </div>
              </form>
            )}

            {mode !== 'reset' && (
              <>
                <div className="my-5 flex items-center gap-3">
                  <div className="h-px flex-1 bg-[#E3E7ED]" />
                  <span className="text-[11px] font-mono uppercase tracking-wider text-[#737D8C]">OR</span>
                  <div className="h-px flex-1 bg-[#E3E7ED]" />
                </div>

                <button
                  type="button"
                  id="google-signin-button"
                  onClick={handleGoogleSignIn}
                  disabled={googleLoading || submitting}
                  className="w-full h-10 flex items-center justify-center gap-2.5 rounded-lg bg-white hover:bg-[#F5F6F8] text-[#202735] font-medium text-sm border border-[#CBD2DC] transition-all shadow-soft disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
                >
                  {googleLoading ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin text-[#35415A]" />
                      <span>Connecting to Google…</span>
                    </>
                  ) : (
                    <>
                      <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                        <path
                          fill="#4285F4"
                          d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                        />
                        <path
                          fill="#34A853"
                          d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                        />
                        <path
                          fill="#FBBC05"
                          d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                        />
                        <path
                          fill="#EA4335"
                          d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                        />
                      </svg>
                      <span>Continue with Google</span>
                    </>
                  )}
                </button>

                <p className="mt-4 text-center text-xs text-[#737D8C]">
                  {mode === 'signin' ? (
                    <>
                      New to PaperPilot?{' '}
                      <button
                        type="button"
                        onClick={() => switchMode('signup')}
                        className="font-semibold text-[#35415A] hover:text-[#202735] hover:underline cursor-pointer"
                      >
                        Create an account
                      </button>
                    </>
                  ) : (
                    <>
                      Already have an account?{' '}
                      <button
                        type="button"
                        onClick={() => switchMode('signin')}
                        className="font-semibold text-[#35415A] hover:text-[#202735] hover:underline cursor-pointer"
                      >
                        Sign in
                      </button>
                    </>
                  )}
                </p>

                {/* Distinct Third Option — Guest Access */}
                <div className="mt-5 pt-4 border-t border-[#E3E7ED]">
                  <Link
                    to="/guest"
                    className="w-full rounded-lg border border-[#E3E7ED] bg-[#F5F6F8] hover:border-[#B6D894] hover:bg-[#E0F8C7]/45 px-4 py-2.5 flex items-center justify-between gap-2 transition-colors group"
                  >
                    <div>
                      <span className="text-xs font-semibold text-[#202735] block">
                        Try PaperPilot without signing up
                      </span>
                      <span className="text-[11px] text-[#737D8C] block">
                        Upload 1 research PDF &amp; generate a full free summary
                      </span>
                    </div>
                    <ArrowRight className="w-4 h-4 text-[#35415A] group-hover:translate-x-0.5 transition-transform shrink-0" />
                  </Link>
                </div>
              </>
            )}

            <div className="mt-5 pt-4 border-t border-[#E3E7ED] flex items-center justify-center gap-1.5 text-[11px] text-[#737D8C]">
              <ShieldCheck className="w-3.5 h-3.5 text-[#3E6B47]" />
              <span>Private per-user paper storage · Firebase Authentication</span>
            </div>
          </div>
        </section>
      </main>

      <footer className="w-full py-3.5 px-6 text-center text-[11px] text-[#737D8C] border-t border-[#E3E7ED] bg-white">
        &copy; {new Date().getFullYear()} PaperPilot · Automatic Literature Review &amp; Research Workspace
      </footer>
    </div>
  );
};
