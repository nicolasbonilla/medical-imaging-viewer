/**
 * ResearchPage — the research behind MSTool-AI and what each study changed in the application (REQ-SAFE-065, RC-139).
 *
 * Every number shown comes from the study's result files (CC0 study cohorts and MSLesSeg, CC BY 4.0). Numbers from data
 * whose licence does not permit commercial use are not shown (PRB-033 a). The publication status is written as it is
 * (PRB-033 c): a manuscript that no journal has reviewed yet.
 */
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { BookOpen, ExternalLink, FlaskConical, ShieldCheck, ScanSearch, GitCompare } from 'lucide-react';
import AppHeader from '@/components/AppHeader';

export const STUDY_REPOSITORY = 'https://github.com/nicolasbonilla/flair-volunteers-protocol';

const FINDINGS: Array<{ value: string; text: string }> = [
  { value: '58%', text: 'of 147 healthy adults younger than 50 met the brain dissemination-in-space pattern on unreviewed FLAMeS lesion maps; all five public tools exceeded the 12% margin derived from expert reading.' },
  { value: '27% vs 89%', text: 'at two sites in adults younger than 50 (9 of 35 vs 14 of 16 at ages 20–25): the rate followed the site and its scanner, not age.' },
  { value: '2 zones', text: 'the frontal horn caps and the posterior periventricular white matter held most of the marks in healthy adults, but about one in five lesions (21.5%) in the expert segmentations of 53 people with MS.' },
  { value: '58% → 16%', text: 'healthy adults younger than 50 with the pattern when the two zones were set aside (post hoc rule); 79% of the 53 MSLesSeg people with MS kept it. Confirmed on independent data under a plan published before counting.' },
];

export default function ResearchPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const card = 'rounded-lg border border-gray-700/60 p-5';
  return (
    <div className="min-h-screen" style={{ background: '#08090C' }}>
      <AppHeader
        title={t('research.title', 'Research')}
        breadcrumbs={[{ label: t('nav.home', 'Home'), path: '/app' }, { label: t('research.title', 'Research') }]}
        onBack={() => navigate(-1)}
      />
      <main id="main-content" className="max-w-5xl mx-auto px-6 py-8" style={{ color: '#E5E7EB' }}>
        <div className="flex items-center gap-3 mb-2">
          <BookOpen className="w-6 h-6 text-brand-400" aria-hidden />
          <h1 style={{ fontSize: 22, fontWeight: 700 }}>{t('research.heading', 'The research behind MSTool-AI')}</h1>
        </div>
        <p className="text-gray-400 mb-8" style={{ fontSize: 14, maxWidth: 760 }}>
          {t('research.intro', 'Each study below was carried out with open data and a protocol fixed in public before the data were seen. What a study found is applied in the application, and the application is tested against the study code.')}
        </p>

        <section id="p1" className={card} style={{ background: '#11141A' }} aria-labelledby="p1-title">
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <span className="px-2 py-0.5 rounded text-[11px] font-semibold border border-amber-500/40 text-amber-300 bg-amber-500/10" data-testid="study-status">
              {t('research.p1.status', 'Manuscript · not yet peer reviewed')}
            </span>
            <span className="px-2 py-0.5 rounded text-[11px] border border-gray-600 text-gray-300">
              {t('research.p1.design', 'Prespecified · protocol timestamped November 27, 2026 · 5 open cohorts')}
            </span>
          </div>
          <h2 id="p1-title" style={{ fontSize: 18, fontWeight: 700, lineHeight: 1.3 }}>
            Automated MS Lesion Maps Meet Dissemination in Space in Most Healthy Young Adults Through Two Periventricular Zones
          </h2>
          <p className="text-gray-400 mt-1" style={{ fontSize: 13 }}>Nicolás Bonilla Vargas, MSc · Independent researcher, Munich, Germany</p>

          <h3 className="mt-6 mb-3 flex items-center gap-2 text-gray-200" style={{ fontSize: 14, fontWeight: 600 }}>
            <FlaskConical className="w-4 h-4" aria-hidden /> {t('research.p1.found', 'What the study found')}
          </h3>
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {FINDINGS.map((f) => (
              <li key={f.value} className="rounded-md border border-gray-700/50 p-3" style={{ background: '#0E1116' }}>
                <div style={{ fontSize: 20, fontWeight: 700, color: '#5AB0E6' }}>{f.value}</div>
                <p className="text-gray-300 mt-1" style={{ fontSize: 13, lineHeight: 1.45 }}>{f.text}</p>
              </li>
            ))}
          </ul>

          <h3 id="zones" className="mt-7 mb-3 flex items-center gap-2 text-gray-200" style={{ fontSize: 14, fontWeight: 600 }}>
            <ScanSearch className="w-4 h-4" aria-hidden /> {t('research.p1.inApp', 'How MSTool-AI uses it')}
          </h3>
          <ul className="space-y-3" style={{ fontSize: 13, lineHeight: 1.5 }}>
            <li className="flex gap-3">
              <span className="mt-1 w-2 h-2 rounded-full bg-amber-400 shrink-0" aria-hidden />
              <span><b>{t('research.p1.zonesTitle', 'Review zones in the lesion table.')}</b>{' '}
                {t('research.p1.zonesText', 'After region classification, every lesion at a frontal horn cap or in the posterior periventricular zone carries a "Review" label, with the same geometry as the study. It is a review aid: nothing is removed, re-classified or recounted, and the dissemination-in-space result does not change. Periventricular MS lesions also occur in these zones.')}</span>
            </li>
            <li className="flex gap-3">
              <span className="mt-1 w-2 h-2 rounded-full bg-brand-400 shrink-0" aria-hidden />
              <span><b>{t('research.p1.reviewTitle', 'Dissemination in space only after review.')}</b>{' '}
                {t('research.p1.reviewText', 'The application evaluates dissemination in space only on a segmentation the physician has confirmed lesion by lesion, and states under every automatic segmentation that tools also mark spots in healthy brains.')}</span>
            </li>
            <li className="flex gap-3">
              <span className="mt-1 w-2 h-2 rounded-full bg-gray-400 shrink-0" aria-hidden />
              <span><b>{t('research.p1.notTitle', 'Not applied: automatic removal.')}</b>{' '}
                {t('research.p1.notText', 'Setting the zones aside automatically removed the pattern from about 1 in 10 people with MS by expert segmentation; it needs prospective evaluation before any clinical use.')}</span>
            </li>
          </ul>

          <h3 className="mt-7 mb-3 flex items-center gap-2 text-gray-200" style={{ fontSize: 14, fontWeight: 600 }}>
            <GitCompare className="w-4 h-4" aria-hidden /> {t('research.p1.tested', 'How the application was tested against the study')}
          </h3>
          <p className="text-gray-300" style={{ fontSize: 13, lineHeight: 1.5 }} data-testid="equivalence">
            {t('research.p1.equivalence', 'The application\'s implementation of the zones was run on the study\'s own cases (healthy adults, people with MS and the independent confirmation data) and compared, lesion by lesion, with the study\'s frozen code: in 9,203 lesions from 352 scans, the zone was the same in every lesion, and position and distance agreed to the last digit shown, except for 3 lesions where a value exactly halfway was rounded the other way.')}
          </p>

          <div className="mt-7 flex flex-wrap gap-3">
            <a href={STUDY_REPOSITORY} target="_blank" rel="noreferrer"
               className="inline-flex items-center gap-2 px-3 py-2 rounded-md border border-brand-500/40 text-brand-400 hover:bg-brand-500/10"
               style={{ fontSize: 13 }}>
              <ExternalLink className="w-4 h-4" aria-hidden /> {t('research.p1.repo', 'Protocol, code and timestamps (public repository)')}
            </a>
          </div>
          <p className="mt-6 flex gap-2 text-gray-500" style={{ fontSize: 12, lineHeight: 1.5 }}>
            <ShieldCheck className="w-4 h-4 shrink-0" aria-hidden />
            {t('research.p1.disclosure', 'Disclosure: the study was carried out by the developer of MSTool-AI. The application\'s own dissemination-in-space rule was not used for any study result. Numbers from the independent confirmation data are not shown here because their licences do not allow commercial use or are unclear; they are reported in the manuscript.')}
          </p>
        </section>
      </main>
    </div>
  );
}
