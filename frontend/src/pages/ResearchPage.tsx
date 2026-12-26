/**
 * ResearchPage — the research behind MSTool-AI and what each study changed in the application (REQ-SAFE-065, RC-139).
 *
 * Every number shown comes from the study's result files (CC0 study cohorts and MSLesSeg, CC BY 4.0). Numbers from data
 * whose licence does not permit commercial use are not shown (PRB-033 a). The publication status is written as it is
 * (PRB-033 c): a manuscript that no journal has reviewed yet. The page says no more than the current manuscript
 * (PRB-039): no cause for the difference between sites, and the independent test with the criteria it did not meet.
 */
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { BookOpen, ExternalLink, FlaskConical, ShieldCheck, ScanSearch, GitCompare } from 'lucide-react';
import AppHeader from '@/components/AppHeader';

export const STUDY_REPOSITORY = 'https://github.com/nicolasbonilla/flair-volunteers-protocol';

const FINDINGS: Array<{ value: string; text: string }> = [
  { value: '58%', text: 'of 147 healthy adults younger than 50 met the brain dissemination-in-space pattern on unreviewed FLAMeS lesion maps; all five public tools exceeded the 12% margin, taken from a published blinded reading of 82 healthy controls.' },
  { value: '27% vs 89%', text: 'at two sites in adults younger than 50 (18 of 68 vs 24 of 28 at ages 19–30). Each site had its own scanner, sequence and people, so this comparison cannot tell which of them made the difference. Age counts too: at the first site, all 28 adults aged 55 to 75 met the pattern.' },
  { value: '2 zones', text: 'the frontal horn caps and the posterior periventricular white matter held 62% of the marks in healthy adults younger than 50 (44% in an independent data set), but also about one in five lesions (21.5%) in the expert segmentations of 53 people with MS.' },
  { value: '58% → 16%', text: 'healthy adults younger than 50 with the pattern when the two zones were set aside (post hoc rule); of the 53 MSLesSeg people with MS, 42 still met it, down from 49. In open data new to the study, under a plan timestamped before those images were downloaded, the proportion fell from 49% to 9% in 76 healthy controls, and 16 of 20 people with MS still met the pattern, down from 20. The main criterion of that plan was met; its two secondary criteria were not.' },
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
          {t('research.intro', 'Each study below used open data and a protocol that was published and timestamped before any image of the people analyzed was downloaded. What a study found is applied in the application, and the application is tested against the study code.')}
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
            Unreviewed automated lesion segmentation and the 2024 McDonald criteria for multiple sclerosis: dissemination in space in healthy adults
          </h2>
          <p className="text-gray-400 mt-1" style={{ fontSize: 13 }}>Nicolás Bonilla Vargas, MSc · Daita AI, Munich, Germany</p>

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
                {t('research.p1.notText', 'Setting the zones aside automatically removed the pattern from about 1 in 10 people with MS by expert segmentation, and from 4 of 20 people with MS on automatic maps in the independent data; it needs prospective evaluation before any clinical use.')}</span>
            </li>
          </ul>

          <h3 className="mt-7 mb-3 flex items-center gap-2 text-gray-200" style={{ fontSize: 14, fontWeight: 600 }}>
            <GitCompare className="w-4 h-4" aria-hidden /> {t('research.p1.tested', 'How the application was tested against the study')}
          </h3>
          <p className="text-gray-300" style={{ fontSize: 13, lineHeight: 1.5 }} data-testid="equivalence">
            {t('research.p1.equivalence', 'The application\'s implementation of the zones was run on the study\'s own cases (healthy adults, people with MS and the independent data) and compared, mark by mark, with the study\'s frozen code: in 4,790 automatic marks and expert-marked lesions from 339 scans, the zone was the same in every one, and position and distance agreed to the last digit shown, except for one where a value exactly halfway was rounded the other way.')}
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
            {t('research.p1.disclosure', 'Disclosure: the study was carried out by the developer of MSTool-AI. The application\'s own dissemination-in-space rule was not used for any study result. All images are open data: CC0, and CC BY 4.0 for MSLesSeg.')}
          </p>
        </section>
      </main>
    </div>
  );
}
