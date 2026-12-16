import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useSelfRegistrationEnabled } from '../services/registrationPolicy';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Lock, Mail, User, Eye, EyeOff, Shield, RefreshCw,
  CheckCircle2, AlertCircle, KeyRound
} from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '../contexts/AuthContext';
import LanguageSelector from '../components/LanguageSelector';
import { authClient, authUrl } from '../services/session';

interface LoginForm {
  username: string;
  password: string;
  captcha_response?: string;
}

interface RegisterForm {
  username: string;
  email: string;
  full_name: string;
  password: string;
  confirm_password: string;
}

interface CaptchaData {
  challenge_id: string;
  /** RC-147 (PRB-035): a picture of the digits (data: URI); the digits are never sent as text. */
  challenge_image: string;
  expires_in_seconds: number;
}

/* RC-166 (PRB-038): no Google / Apple / GitHub buttons — they did nothing but say "coming soon". */

export default function LoginPage() {
  const navigate = useNavigate();
  const { login, loginWithPasskey, register, isAuthenticated } = useAuth();
  const { t } = useTranslation();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  // PRB-020: the Register tab and form exist only when the server says self-registration is on.
  const selfRegistration = useSelfRegistrationEnabled();
  const activeMode: 'login' | 'register' = selfRegistration ? mode : 'login';
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [requiresCaptcha, setRequiresCaptcha] = useState(false);
  const [captchaData, setCaptchaData] = useState<CaptchaData | null>(null);

  useEffect(() => {
    if (isAuthenticated) navigate('/app', { replace: true });
  }, [isAuthenticated, navigate]);

  const [loginForm, setLoginForm] = useState<LoginForm>({ username: '', password: '', captcha_response: '' });
  const [registerForm, setRegisterForm] = useState<RegisterForm>({ username: '', email: '', full_name: '', password: '', confirm_password: '' });
  const [passwordStrength, setPasswordStrength] = useState({ score: 0, feedback: [] as string[] });

  const generateCaptcha = async () => {
    try {
      // CAPA-015: same origin as the login it protects (hosting rewrite of /api/v1/auth/**)
      const response = await authClient.post(authUrl('/captcha'), { difficulty: 'medium' });
      setCaptchaData(response.data);
      setRequiresCaptcha(true);
    } catch {
      toast.error(t('auth.captchaGenerationFailed', 'Failed to generate CAPTCHA'));
    }
  };

  useEffect(() => {
    const password = mode === 'register' ? registerForm.password : '';
    if (!password) { setPasswordStrength({ score: 0, feedback: [] }); return; }
    let score = 0;
    const feedback: string[] = [];
    if (password.length >= 12) { score += 2; feedback.push(t('auth.passwordRequirements.goodLength', 'Good length')); }
    else if (password.length >= 8) { score += 1; feedback.push(t('auth.passwordRequirements.considerLonger', 'Consider longer password')); }
    if (/[A-Z]/.test(password)) score += 1;
    if (/[a-z]/.test(password)) score += 1;
    if (/[0-9]/.test(password)) score += 1;
    if (/[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]/.test(password)) score += 1;
    const diversity = [/[A-Z]/, /[a-z]/, /[0-9]/, /[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]/].filter(r => r.test(password)).length;
    if (diversity === 4) feedback.push(t('auth.passwordRequirements.excellentDiversity', 'Excellent diversity'));
    else if (diversity >= 3) feedback.push(t('auth.passwordRequirements.goodDiversity', 'Good diversity'));
    setPasswordStrength({ score, feedback });
  }, [registerForm.password, mode, t]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      await login(loginForm.username, loginForm.password,
        requiresCaptcha && captchaData ? captchaData.challenge_id : undefined,
        requiresCaptcha ? loginForm.captcha_response : undefined);
      localStorage.setItem('last_username', loginForm.username);
      toast.success(t('auth.welcomeBack'));
      navigate('/app', { replace: true });
    } catch (error: any) {
      const errMsg = error.response?.data?.detail || error.response?.data?.error?.message || '';
      if (error.response?.status === 400 && errMsg.toLowerCase().includes('captcha')) {
        setRequiresCaptcha(true); await generateCaptcha();
        toast.warning(t('auth.captchaRequired', 'CAPTCHA required'));
      } else if (errMsg) toast.error(errMsg);
      else toast.error(t('auth.loginFailed'));
    } finally { setLoading(false); }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selfRegistration) return;   // PRB-020: never sent while the server says self-registration is off
    if (registerForm.password !== registerForm.confirm_password) { toast.error(t('auth.passwordsDoNotMatch')); return; }
    if (passwordStrength.score < 4) { toast.error(t('auth.passwordTooWeak')); return; }
    setLoading(true);
    try {
      await register({ username: registerForm.username, email: registerForm.email, password: registerForm.password, full_name: registerForm.full_name });
      toast.success(t('auth.registrationSuccess'));
      navigate('/app', { replace: true });
    } catch (error: any) {
      toast.error(error.response?.data?.detail || t('auth.registrationFailed'));
    } finally { setLoading(false); }
  };

  const getPasswordStrengthColor = () => {
    if (passwordStrength.score >= 6) return 'bg-clinical-good';
    if (passwordStrength.score >= 4) return 'bg-clinical-warn';
    return 'bg-clinical-crit';
  };

  const getPasswordStrengthLabel = () => {
    if (passwordStrength.score >= 6) return t('auth.passwordStrong');
    if (passwordStrength.score >= 4) return t('auth.passwordModerate');
    return t('auth.passwordWeak');
  };

  return (
    <div
      className="min-h-screen flex items-center justify-center p-4 relative overflow-hidden bg-surface-void"
      style={{
        // Calm, precise ground: a single soft accent glow + a faint technical grid.
        // Replaces the video + animated blobs + glassmorphism the design audit flagged
        // as generic and unserious for a Class C device.
        backgroundImage:
          'radial-gradient(60rem 60rem at 50% -10%, rgba(53,180,196,0.10), transparent 60%),' +
          'linear-gradient(#12151C 1px, transparent 1px), linear-gradient(90deg, #12151C 1px, transparent 1px)',
        backgroundSize: 'auto, 40px 40px, 40px 40px',
      }}
    >

      {/* Language Selector */}
      <div className="absolute top-6 right-6 z-50">
        <LanguageSelector variant="minimal" />
      </div>

      {/* Main card */}
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: 'easeOut' }}
        className="w-full max-w-md relative z-10">
        <div className="bg-surface-raised border border-surface-border rounded-2xl shadow-xl shadow-black/40 p-8">

          {/* Logo */}
          <div className="text-center mb-6">
            <div className="inline-flex items-center justify-center h-14 w-14 bg-brand-950 border border-brand-500/30 rounded-xl mb-3">
              <Shield className="w-7 h-7 text-brand-400" />
            </div>
            <h1 className="text-2xl font-semibold text-ink-base mb-1 tracking-tight">MSTool-AI</h1>
            {/* PRB-022 (coordinator finding after the re-review of PR #70): this read "AI-Powered Brain MRI Analysis ·
                IEC 62304 Class C Medical Device" — a medical-device claim for a research prototype with no CE marking, and
                a software safety class (IEC 62304) presented as a device class. */}
            <p className="text-ink-muted text-xs">
              {t('auth.productTagline', 'Brain MRI research prototype')}
            </p>
          </div>

          {/* Mode toggle — only when the server allows self-registration (PRB-020). Otherwise accounts are
              created by an administrator, and the page says so. */}
          {selfRegistration ? (
            <div className="flex gap-1 mb-5 p-1 bg-surface-base border border-surface-border rounded-lg">
              <button onClick={() => setMode('login')}
                className={`flex-1 py-2 px-4 rounded-md text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 ${activeMode === 'login' ? 'bg-brand-500 text-surface-void' : 'text-ink-muted hover:text-ink-base'}`}>
                {t('auth.login')}
              </button>
              <button onClick={() => setMode('register')}
                className={`flex-1 py-2 px-4 rounded-md text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 ${activeMode === 'register' ? 'bg-brand-500 text-surface-void' : 'text-ink-muted hover:text-ink-base'}`}>
                {t('auth.register')}
              </button>
            </div>
          ) : (
            <p className="mb-5 text-center text-xs text-ink-muted">
              {t('auth.accountsByAdministrator', 'Accounts are created by an administrator. Contact your administrator for access.')}
            </p>
          )}

          <AnimatePresence mode="wait">
            {activeMode === 'login' ? (
              <motion.form key="login" initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 20 }}
                transition={{ duration: 0.3 }} onSubmit={handleLogin} className="space-y-4">

                {/* Username */}
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.username')}</label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type="text" autoComplete="username" value={loginForm.username}
                      onChange={(e) => setLoginForm({ ...loginForm, username: e.target.value })}
                      className="w-full pl-10 pr-4 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.usernamePlaceholder')} required />
                  </div>
                </div>

                {/* Password */}
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.password')}</label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type={showPassword ? 'text' : 'password'} autoComplete="current-password"
                      value={loginForm.password}
                      onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })}
                      className="w-full pl-10 pr-12 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.passwordPlaceholder')} required />
                    <button type="button" onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink-base transition-colors">
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                {/* CAPTCHA */}
                {requiresCaptcha && captchaData && (
                  <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} className="space-y-2">
                    <label className="flex items-center gap-2 text-xs font-medium text-ink-muted"><KeyRound className="w-3 h-3" />{t('auth.captchaTitle')}</label>
                    <div className="bg-surface-base border border-surface-border rounded-lg p-3">
                      <img src={captchaData.challenge_image} alt={t('auth.captchaImageAlt', 'Security code: type the digits in the picture')} className="mx-auto mb-2 h-14 rounded" data-testid="captcha-image" />
                      <input type="text" autoComplete="off" value={loginForm.captcha_response}
                        onChange={(e) => setLoginForm({ ...loginForm, captcha_response: e.target.value })}
                        className="w-full px-3 py-2 bg-surface-base border border-surface-border rounded-lg text-ink-base text-center text-lg font-mono tracking-widest focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60"
                        placeholder="• • • • • •" maxLength={10} required />
                      <button type="button" onClick={generateCaptcha}
                        className="mt-1.5 w-full flex items-center justify-center gap-1 text-xs text-ink-muted hover:text-ink-base transition-colors">
                        <RefreshCw className="w-3 h-3" />{t('auth.captchaRefresh')}
                      </button>
                    </div>
                  </motion.div>
                )}

                {/* Login button */}
                <button type="submit" disabled={loading}
                  className="w-full py-2.5 bg-brand-500 hover:bg-brand-400 text-surface-void text-sm font-medium rounded-xl shadow-lg transition-all disabled:opacity-50 flex items-center justify-center gap-2">
                  {loading ? <><RefreshCw className="w-4 h-4 animate-spin" />{t('auth.loggingIn')}</> : <><Shield className="w-4 h-4" />{t('auth.loginButton')}</>}
                </button>

                {/* Passkey (RC-166: the only other way to sign in; its messages in the user's language) */}
                {window.PublicKeyCredential && (
                  <>
                <div className="flex items-center gap-3">
                  <div className="flex-1 h-px bg-surface-border" />
                  <span className="text-[10px] text-ink-faint uppercase tracking-wider">{t('auth.orUsePasskey', 'or sign in with a passkey')}</span>
                  <div className="flex-1 h-px bg-surface-border" />
                </div>
                <div className="flex items-center justify-center gap-3">
                    <button type="button" disabled={loading} title={t('auth.passkey', 'Passkey')} aria-label={t('auth.passkey', 'Passkey')}
                      data-testid="passkey-button"
                      onClick={async () => {
                        const username = loginForm.username || localStorage.getItem('last_username') || '';
                        if (!username) { toast.error(t('auth.passkeyUsernameFirst', 'Enter your username first')); return; }
                        setLoading(true);
                        try {
                          await loginWithPasskey(username);
                          localStorage.setItem('last_username', username);
                          toast.success(t('auth.welcomeBack'));
                          navigate('/app', { replace: true });
                        } catch (err: any) {
                          toast.error(err?.response?.data?.detail || t('auth.passkeyFailed', 'Sign-in with a passkey failed'));
                        } finally { setLoading(false); }
                      }}
                      className="w-12 h-12 bg-surface-raised hover:bg-surface-hover border border-surface-border rounded-xl flex items-center justify-center transition-all disabled:opacity-50">
                      <KeyRound className="w-5 h-5 text-ink-base" />
                    </button>
                </div>
                  </>
                )}
              </motion.form>
            ) : (
              <motion.form key="register" initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -20 }}
                transition={{ duration: 0.3 }} onSubmit={handleRegister} className="space-y-3">
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.fullName')}</label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type="text" autoComplete="name" value={registerForm.full_name}
                      onChange={(e) => setRegisterForm({ ...registerForm, full_name: e.target.value })}
                      className="w-full pl-10 pr-4 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.fullNamePlaceholder')} required />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.username')}</label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type="text" autoComplete="username" value={registerForm.username}
                      onChange={(e) => setRegisterForm({ ...registerForm, username: e.target.value })}
                      className="w-full pl-10 pr-4 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.usernameRegisterPlaceholder')} pattern="[a-zA-Z0-9_-]+" required />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.email')}</label>
                  <div className="relative">
                    <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type="email" autoComplete="email" value={registerForm.email}
                      onChange={(e) => setRegisterForm({ ...registerForm, email: e.target.value })}
                      className="w-full pl-10 pr-4 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.emailPlaceholder')} required />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.password')}</label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type={showPassword ? 'text' : 'password'} autoComplete="new-password"
                      value={registerForm.password}
                      onChange={(e) => setRegisterForm({ ...registerForm, password: e.target.value })}
                      className="w-full pl-10 pr-12 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.createPasswordPlaceholder')} minLength={12} required />
                    <button type="button" onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink-base transition-colors">
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  {registerForm.password && (
                    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-1.5">
                      <div className="flex items-center justify-between text-[10px] text-ink-faint mb-0.5">
                        <span>{t('auth.passwordStrength')}</span><span className="font-medium">{getPasswordStrengthLabel()}</span>
                      </div>
                      <div className="h-1.5 bg-surface-base rounded-full overflow-hidden">
                        <motion.div className={`h-full ${getPasswordStrengthColor()}`} initial={{ width: 0 }} animate={{ width: `${(passwordStrength.score / 8) * 100}%` }} />
                      </div>
                    </motion.div>
                  )}
                </div>
                <div>
                  <label className="block text-xs font-medium text-ink-muted mb-1.5">{t('auth.confirmPassword')}</label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ink-faint" />
                    <input type={showConfirmPassword ? 'text' : 'password'} autoComplete="new-password"
                      value={registerForm.confirm_password}
                      onChange={(e) => setRegisterForm({ ...registerForm, confirm_password: e.target.value })}
                      className="w-full pl-10 pr-12 py-2.5 bg-surface-base border border-surface-border rounded-lg text-ink-base text-sm placeholder-ink-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/60 transition-all"
                      placeholder={t('auth.confirmPasswordPlaceholder')} required />
                    <button type="button" onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink-base transition-colors">
                      {showConfirmPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  {registerForm.confirm_password && registerForm.password !== registerForm.confirm_password && (
                    <div className="mt-1 flex items-center gap-1 text-[10px] text-red-400"><AlertCircle className="w-3 h-3" />{t('auth.passwordsDoNotMatch')}</div>
                  )}
                  {registerForm.confirm_password && registerForm.password === registerForm.confirm_password && (
                    <div className="mt-1 flex items-center gap-1 text-[10px] text-green-400"><CheckCircle2 className="w-3 h-3" />{t('auth.passwordsMatch')}</div>
                  )}
                </div>
                <button type="submit" disabled={loading || registerForm.password !== registerForm.confirm_password}
                  className="w-full py-2.5 bg-brand-500 hover:bg-brand-400 text-surface-void text-sm font-medium rounded-xl shadow-lg transition-all disabled:opacity-50 flex items-center justify-center gap-2">
                  {loading ? <><RefreshCw className="w-4 h-4 animate-spin" />{t('auth.creatingAccount')}</> : <>{t('auth.registerButton')}</>}
                </button>
              </motion.form>
            )}
          </AnimatePresence>

          {/* PRB-022: only facts the device can back. Removed: "HIPAA 2026", "ISO 27001 2022" (no assessment or
              certification exists), "TLS 1.3" (the minimum version is not enforced: REQ-SEC-001 says TLS 1.2 or
              higher) and the footer "MFA enforced · NIST SP 800-63B AAL2 · Data never leaves your jurisdiction"
              (sign-in is password-only, passkeys optional; nothing enforces a second factor; the AI report service
              is outside the user's jurisdiction). */}
          <div className="mt-6 pt-5 border-t border-white/[0.08]">
            <div className="flex items-center justify-center gap-1.5 flex-wrap">
              {/* Review of PR #70, m7: the "IEC 62304 · Class C" badge looked like the removed certification badges;
                  no conformity assessment exists (REQ-REG-011). The subtitle wording is an owner decision (PRB-022). */}
              {[
                { label: 'AES-256', sub: 'At rest' },
              ].map(b => (
                <span key={b.label} className="inline-flex flex-col items-center px-2 py-1 rounded-lg bg-surface-base border border-surface-border">
                  <span className="text-[9px] font-bold text-gray-300 leading-none">{b.label}</span>
                  <span className="text-[7px] text-ink-faint leading-none mt-0.5">{b.sub}</span>
                </span>
              ))}
            </div>
            <div className="flex items-center justify-center gap-3 mt-3 text-[9px] text-ink-faint">
              <a href="#" className="hover:text-gray-300 transition-colors">Privacy Policy</a>
              <span>·</span>
              <a href="#" className="hover:text-gray-300 transition-colors">Terms of Service</a>
              <span>·</span>
              <a href="#" className="hover:text-gray-300 transition-colors">Cookie Policy</a>
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
