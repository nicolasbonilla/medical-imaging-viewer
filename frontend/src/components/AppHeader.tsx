/**
 * AppHeader — persistent header bar + breadcrumb navigation.
 *
 * Design System compliance:
 * - App bar: h-[48px], bg-gray-900/90
 * - Breadcrumb: h-[36px], bg-gray-800/50
 * - All header controls: 36×36px (md button size), gap-4
 * - Border radius: 6px (radius-md)
 * - Typography: app name 14px/700, breadcrumb 12px/400
 *
 * @module components/AppHeader
 */

import { ChevronRight, Brain, BookOpen } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation } from 'react-router-dom';
import ThemeToggle from './ThemeToggle';
import LanguageSelector from './LanguageSelector';
import UserMenu from './UserMenu';

export interface BreadcrumbItem {
  label: string;
  path?: string;
}

interface AppHeaderProps {
  title?: string;
  subtitle?: string;
  breadcrumbs?: BreadcrumbItem[];
  rightControls?: React.ReactNode;
  compact?: boolean;
  onBack?: () => void;
  /**
   * RC-168 (REQ-SAFE-078, PRB-038): asked before any in-app link of the header (logo, research, breadcrumbs, profile,
   * sign out) leaves the page; false keeps the user where they are. The viewer passes the RC-157 unsaved-work question.
   */
  confirmLeave?: () => boolean;
}

export default function AppHeader({
  breadcrumbs,
  rightControls,
  onBack,
  confirmLeave,
}: AppHeaderProps) {
  const { t } = useTranslation();
  /** RC-168: a header link leaves only when nothing would be lost, or the user agreed. */
  const guardLeave = (e: React.MouseEvent) => {
    if (confirmLeave && !confirmLeave()) e.preventDefault();
  };
  const location = useLocation();
  const autoBreadcrumbs: BreadcrumbItem[] = breadcrumbs || (() => {
    const parts = location.pathname.split('/').filter(Boolean);
    const items: BreadcrumbItem[] = [];
    if (parts.length > 1) {
      items.push({ label: 'Home', path: '/app' });
    }
    return items;
  })();

  return (
    <header className="relative" style={{ zIndex: 200 }}>

      {/* ── LINE 1: App bar — 60px (12+36+12), padding 24px ── */}
      <div
        className="border-b border-gray-700"
        style={{
          height: 60,
          display: 'flex',
          alignItems: 'center',
          padding: '0 24px',
          background: '#0E1014',
        }}
      >
        {/* Left: Logo + name — gap 8px (4px grid) */}
        <Link
          to="/app"
          onClick={guardLeave}
          className="flex items-center no-underline"
          style={{ gap: 8 }}
          aria-label="MSTool-AI Home"
        >
          <div
            className="flex items-center justify-center bg-brand-950 border border-brand-500/30"
            style={{ width: 36, height: 36, borderRadius: 6 }}
          >
            <Brain style={{ width: 18, height: 18, color: 'white' }} />
          </div>
          <span style={{ fontSize: 14, fontWeight: 700, color: '#F9FAFB' }}>
            MSTool-AI
          </span>
        </Link>

        {/* Right: controls — ALL 36×36, gap 4px per Design System §2 */}
        <div
          className="ml-auto flex items-center"
          style={{ gap: 4 }}
        >
          {rightControls && (
            <>
              {rightControls}
              <div style={{ width: 1, height: 24, background: '#232833', margin: '0 8px' }} />
            </>
          )}
          <Link
            to="/app/research"
            onClick={guardLeave}
            className="flex items-center no-underline text-gray-300 hover:text-white border border-gray-700 hover:border-brand-500/50"
            style={{ height: 36, padding: '0 10px', gap: 6, borderRadius: 6, fontSize: 13 }}
            data-testid="nav-research"
            title={t('research.navTitle', 'The research behind MSTool-AI and what it changed in the application')}
          >
            <BookOpen style={{ width: 16, height: 16 }} aria-hidden />
            <span>{t('research.title', 'Research')}</span>
          </Link>
          <ThemeToggle variant="minimal" />
          <LanguageSelector variant="minimal" />
          <UserMenu confirmLeave={confirmLeave} />
        </div>
      </div>

      {/* ── LINE 2: Breadcrumb — 32px, padding 24px ── */}
      {autoBreadcrumbs.length > 0 && (
        <div
          className="border-b border-gray-700/30"
          style={{
            height: 32,
            display: 'flex',
            alignItems: 'center',
            padding: '0 24px',
            background: '#1a2332',
          }}
        >
          <nav aria-label="Breadcrumb" className="flex items-center" style={{ gap: 6 }}>
            {onBack && (
              <button
                onClick={onBack}
                className="text-gray-400 hover:text-gray-200 transition-colors"
                style={{ marginRight: 4, display: 'flex', alignItems: 'center' }}
                aria-label="Go back"
              >
                <ChevronRight style={{ width: 14, height: 14, transform: 'rotate(180deg)' }} />
              </button>
            )}
            {autoBreadcrumbs.map((item, i) => (
              <span key={i} className="flex items-center" style={{ gap: 6 }}>
                {i > 0 && (
                  <ChevronRight
                    style={{ width: 12, height: 12, color: '#2A303C', flexShrink: 0 }}
                  />
                )}
                {item.path ? (
                  <Link
                    to={item.path}
                    onClick={guardLeave}
                    className="hover:text-blue-400 transition-colors"
                    style={{ fontSize: 12, fontWeight: 400, color: '#96A0B0' }}
                  >
                    {item.label}
                  </Link>
                ) : (
                  <span
                    aria-current="page"
                    style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2' }}
                  >
                    {item.label}
                  </span>
                )}
              </span>
            ))}
          </nav>
        </div>
      )}
    </header>
  );
}
