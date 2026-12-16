/**
 * AIReportPanel - Brain MRI Report Generation Panel.
 *
 * Allows users to generate structured radiology reports using Claude API.
 * Features:
 * - Template selection (general, stroke, tumor, dementia)
 * - Language selection (en, es, de)
 * - Clinical findings input
 * - Integrates volumetry data when available
 * - Report viewer with copy/export
 *
 * @module components/AIReportPanel
 */

import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { textToCopy } from '@/utils/aiInTesting'; // RC-130 (REQ-SAFE-060, DRAFT): the notice goes with the copied text
import { useMutation, useQuery } from '@tanstack/react-query';
import { aiReportAPI } from '@/api/aiReport';
import { segmentationAPI } from '@/api/segmentation';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { segmentationWorkUnsaved } from '@/utils/unsavedWork';
import type {
  ReportTemplateType,
  ReportGenerateRequest,
  ReportResponse,
  ReportTemplateInfo,
} from '@/types';

interface AIReportPanelProps {
  volumetry?: Record<string, any> | null;
  patientAge?: number;
  patientSex?: 'M' | 'F';
  onReportGenerated?: (report: ReportResponse) => void;
}

// CAPA-014 (third review, R4): the server adds at most this many characters of each typed field to the draft
// (`MAX_TYPED_CHARS` in backend/app/api/routes/ai_report.py); the fields stop there and show the count.
const MAX_TYPED_CHARS = 5000;
// Tenth independent review of PR #78, I16 (DRAFT, PENDING owner approval): every error of the report route carries a
// machine-readable code (`error.code`, its parameters in `error.details`; backend ai_report.REPORT_ERROR_CODES). The
// panel maps the CODE to its own message — never a message prefix, never the HTTP status alone. One shared fixture
// (backend/tests/fixtures/report_error_codes.json) is read by the backend tests and by AIReportPanel.errorCodes.test.tsx.
const REPORT_ERROR_MESSAGES: Record<string, [key: string, english: string]> = {
  nothing_to_report: ['report.noMeasurements', 'No measurements are available for this study. Open a segmentation and run its analysis first: a report without measurements would be invented.'],
  segmentation_required: ['report.errors.segmentationRequired', "Open a segmentation first: the report is written for one analysed segmentation, and the request is checked against its patient's record. Nothing was sent to the AI service."],
  segmentation_not_found: ['report.errors.segmentationNotFound', 'The segmentation of this report was not found, or you may not open it. Nothing was sent to the AI service.'],
  segmentation_conflict: ['report.errors.segmentationConflict', 'The measurements belong to another segmentation than the one open. Reload the segmentation and try again. Nothing was sent to the AI service.'],
  request_invalid: ['report.errors.requestInvalid', 'The request for the report was not valid, so no draft was written. Nothing was sent to the AI service.'],
  geometry_unreadable: ['report.geometryUnreadable', 'The image geometry could not be read, so the report was not generated. Nothing was sent to the AI service.'],
  lesion_table_failed: ['report.lesionTableFailed', 'The lesion measurements could not be computed on the server, so the report was not generated. Nothing was sent to the AI service.'],
  implausible_measurement: ['report.errors.implausibleMeasurement', 'The {{measurement}} computed by the segmentation analysis is outside its plausible range, so no draft was written. Re-run the analysis or check the segmentation. Nothing was sent to the AI service.'],
  patient_record_unavailable: ['report.errors.patientRecordUnavailable', "The patient's record could not be read, so the request could not be checked and nothing was sent to the AI service. Try again later."],
  label_in_record: ['report.errors.labelInRecord', 'A label typed in the application reached the measurement record, so nothing was sent to the AI service and no draft was written. Please report this error.'],
  not_sent: ['report.errors.notSent', 'A safety check refused the request, so nothing was sent to the AI service and no draft was written.'],
  report_failed: ['report.errors.reportFailed', 'The report could not be generated because of an internal error; no draft was written.'],
};
// The measurements an implausible-measurement error can name (`error.details.field`), as the physician reads them —
// exactly the fields the server range-checks in what the report renders (eleventh review of PR #78, M1: a test derives
// them from the projection).
const MEASUREMENT_NAMES: Record<string, string> = {
  total_count: 'lesion count', total_burden_mm3: 'total lesion volume', total_burden_ml: 'total lesion volume',
  size_distribution: 'lesion size distribution', lesion_count: 'lesion count of a region',
  regions_with_lesions: 'number of regions with lesions',
  burden_tp1_ml: 'lesion volume of the previous visit', burden_tp2_ml: 'lesion volume of this visit',
  total_lesions_tp1: 'lesion count of the previous visit', total_lesions_tp2: 'lesion count of this visit',
  status_counts: 'change counts of the comparison', change_candidates: 'change candidates of the comparison',
  new_lesion_min_diameter_mm: 'minimum size of a new lesion', total_brain_volume_ml: 'total brain volume',
  intracranial_volume_ml: 'intracranial volume',
};

/** The server's error code and its parameters ({"error": {"code", "details"}}), when the server sent them. */
function serverError(error: unknown): { code?: string; details: Record<string, unknown> } {
  const e = (error as any)?.response?.data?.error;
  if (!e || typeof e !== 'object') return { details: {} };
  return {
    code: typeof e.code === 'string' ? e.code : undefined,
    details: e.details && typeof e.details === 'object' ? e.details : {},
  };
}

function TypedCount({ testId, length }: { testId: string; length: number }) {
  return (
    <div data-testid={testId} className="text-[10px] text-right text-gray-400 dark:text-gray-500 mt-0.5">
      {`${length} / ${MAX_TYPED_CHARS}`}
    </div>
  );
}

export const AIReportPanel: React.FC<AIReportPanelProps> = ({
  volumetry,
  patientAge,
  patientSex,
  onReportGenerated,
}) => {
  const { t, i18n } = useTranslation();
  const [template, setTemplate] = useState<ReportTemplateType>('general');
  const [language, setLanguage] = useState(i18n.language || 'en');
  const [indication, setIndication] = useState('');
  const [technique, setTechnique] = useState('');
  const [observations, setObservations] = useState('');
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [copied, setCopied] = useState(false);
  // RC-160 (PRB-037 item 8): the report is of the SAVED mask — while the open segmentation has changes not saved it is
  // not requested; and a lesion reading that could not be read is said, never left out in silence.
  const unsavedSegmentationWork = useSegmentationStore(segmentationWorkUnsaved);
  const [missingLesionData, setMissingLesionData] = useState<string[] | null>(null);

  // Fetch available templates
  const { data: templates } = useQuery({
    queryKey: ['report-templates'],
    queryFn: () => aiReportAPI.listTemplates(),
    staleTime: 60 * 60 * 1000, // 1 hour
  });

  // Generate report mutation
  const generateMutation = useMutation({
    mutationFn: (req: ReportGenerateRequest) => aiReportAPI.generateReport(req),
    onSuccess: (data) => {
      setReport(data);
      onReportGenerated?.(data);
    },
  });

  const handleGenerate = async () => {
    const findings: Record<string, any> = {};
    if (indication) findings.clinical_indication = indication;
    if (technique) findings.technique = technique;
    if (observations) findings.additional_observations = observations;
    if (patientAge) findings.patient_age = patientAge;
    if (patientSex) findings.patient_sex = patientSex;

    // RC-160: never a report of a mask other than the one on screen — refused while changes are not saved
    if (unsavedSegmentationWork) return;
    setMissingLesionData(null);

    // Auto-collect lesion analysis and DIS data from active segmentation
    const activeSegId = useSegmentationStore.getState().currentSegmentation?.segmentation_id;
    if (activeSegId) {
      // RC-160: a reading that fails is named and the report is NOT requested (it left the lesion data out silently)
      const missing: string[] = [];
      const [lesionData, disData] = await Promise.all([
        segmentationAPI.analyzeLesions(activeSegId).catch(() => { missing.push('lesion_analysis'); return null; }),
        segmentationAPI.getDISAssessment(activeSegId).catch(() => { missing.push('dis_assessment'); return null; }),
      ]);
      if (missing.length > 0) {
        setMissingLesionData(missing);
        return;
      }
      if (lesionData) {
        findings.lesion_analysis = lesionData;
      }
      if (disData) {
        findings.dis_assessment = disData;
      }
    }

    generateMutation.mutate({
      template_type: template,
      language,
      findings,
      volumetry: volumetry || null,
      // CAPA-014 (RC-065): the server removes this patient's identifiers before calling the provider
      // PRB-003 (review of PR #68, finding 2): the server derives the DIS state for this segmentation only.
      ...(activeSegId ? { segmentation_id: activeSegId } : {}),
    });
  };

  const handleCopy = async () => {
    if (!report) return;
    try {
      await navigator.clipboard.writeText(textToCopy(report));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback for older browsers
      const textarea = document.createElement('textarea');
      textarea.value = textToCopy(report);
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleReset = () => {
    setReport(null);
    generateMutation.reset();
  };

  // I16 (tenth review): the message of the server's error code; a code the panel does not know (or no server answer at
  // all) keeps the transport's text or the generic message.
  const errorMessage = (error: unknown): string => {
    const { code, details } = serverError(error);
    const entry = code ? REPORT_ERROR_MESSAGES[code] : undefined;
    if (!entry) return (error as Error)?.message || t('report.generateError', 'Report generation failed');
    if (code === 'implausible_measurement') {
      const field = typeof details.field === 'string' ? details.field : '';
      const measurement = field in MEASUREMENT_NAMES
        ? t(`report.measurementNames.${field}`, MEASUREMENT_NAMES[field])
        : t('report.measurementNames.unknown', 'measurement');
      return t(entry[0], { defaultValue: entry[1], measurement });
    }
    return t(entry[0], entry[1]);
  };

  const templateIcons: Record<ReportTemplateType, string> = {
    general: 'M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z',
    ms_activity: 'M13 10V3L4 14h7v7l9-11h-7z',
    ms_comprehensive: 'M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z',
    ms_lesion_burden: 'M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z',
    ms_longitudinal: 'M13 7h8m0 0v8m0-8l-8 8-4-4-6 6',
  };

  return (
    <div className="space-y-3">
          {/* Report not yet generated */}
          {!report && (
            <>
              {/* Template selection */}
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
                  {t('report.template', 'Template')}
                </label>
                <div className="grid grid-cols-2 gap-1">
                  {(templates ?? [
                    { id: 'general', name: t('report.templates.general', 'General'), description: '' },
                    { id: 'ms_activity', name: t('report.templates.ms_activity', 'MS Activity'), description: '' },
                    { id: 'ms_lesion_burden', name: t('report.templates.ms_lesion_burden', 'Lesion Burden'), description: '' },
                  ] as ReportTemplateInfo[]).map((tmpl) => (
                    <button
                      key={tmpl.id}
                      onClick={() => setTemplate(tmpl.id)}
                      className={`px-2 py-1.5 rounded text-xs font-medium transition-colors flex items-center gap-1.5 ${
                        template === tmpl.id
                          ? 'bg-amber-500 text-white shadow-sm'
                          : 'bg-white/60 dark:bg-gray-800/60 hover:bg-white dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 border border-gray-200/50 dark:border-gray-700/50'
                      }`}
                      title={tmpl.description}
                    >
                      <svg className="w-3.5 h-3.5 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d={templateIcons[tmpl.id] || templateIcons.general} />
                      </svg>
                      <span className="truncate">{tmpl.name}</span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Language selection */}
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
                  {t('report.language', 'Language')}
                </label>
                <div className="flex gap-1">
                  {[
                    { code: 'en', label: 'EN' },
                    { code: 'es', label: 'ES' },
                    { code: 'de', label: 'DE' },
                  ].map((lang) => (
                    <button
                      key={lang.code}
                      onClick={() => setLanguage(lang.code)}
                      className={`flex-1 px-2 py-1 rounded text-xs transition-colors ${
                        language === lang.code
                          ? 'bg-amber-500 text-white'
                          : 'bg-white/60 dark:bg-gray-800/60 hover:bg-white dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 border border-gray-200/50 dark:border-gray-700/50'
                      }`}
                    >
                      {lang.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Clinical indication */}
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
                  {t('report.indication', 'Clinical Indication')}
                </label>
                <input
                  type="text"
                  data-testid="report-indication-input"
                  maxLength={MAX_TYPED_CHARS}
                  value={indication}
                  onChange={(e) => setIndication(e.target.value)}
                  placeholder={t('report.indicationPlaceholder', 'e.g., Headache, rule out mass')}
                  className="w-full px-2 py-1.5 bg-white/80 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded text-xs text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:border-amber-500"
                />
                <TypedCount testId="report-indication-count" length={indication.length} />
              </div>

              {/* Technique */}
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
                  {t('report.technique', 'Technique/Sequences')}
                </label>
                <input
                  type="text"
                  data-testid="report-technique-input"
                  maxLength={MAX_TYPED_CHARS}
                  value={technique}
                  onChange={(e) => setTechnique(e.target.value)}
                  placeholder={t('report.techniquePlaceholder', 'e.g., T1, T2, FLAIR, DWI, Gd+')}
                  className="w-full px-2 py-1.5 bg-white/80 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded text-xs text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:border-amber-500"
                />
                <TypedCount testId="report-technique-count" length={technique.length} />
              </div>

              {/* Additional observations */}
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
                  {t('report.observations', 'Additional Observations')}
                </label>
                <textarea
                  data-testid="report-observations-input"
                  maxLength={MAX_TYPED_CHARS}
                  value={observations}
                  onChange={(e) => setObservations(e.target.value)}
                  placeholder={t('report.observationsPlaceholder', 'Any additional findings or context...')}
                  rows={2}
                  className="w-full px-2 py-1.5 bg-white/80 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded text-xs text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:border-amber-500 resize-none"
                />
                <TypedCount testId="report-observations-count" length={observations.length} />
              </div>

              {/* Active segmentation indicator — lesion data will be auto-collected */}
              {useSegmentationStore.getState().currentSegmentation && (
                <div className="flex items-center gap-1.5 px-2 py-1.5 bg-blue-50 dark:bg-blue-900/30 border border-blue-200 dark:border-blue-800 rounded">
                  <svg className="w-3.5 h-3.5 text-blue-500 dark:text-blue-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                  </svg>
                  <span className="text-xs text-blue-700 dark:text-blue-300">
                    {t('report.lesionDataIncluded', 'Lesion analysis data will be auto-collected')}
                  </span>
                </div>
              )}

              {/* Volumetry indicator */}
              {volumetry && (
                <div className="flex items-center gap-1.5 px-2 py-1.5 bg-purple-50 dark:bg-purple-900/30 border border-purple-200 dark:border-purple-800 rounded">
                  <svg className="w-3.5 h-3.5 text-purple-500 dark:text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
                  </svg>
                  <span className="text-xs text-purple-700 dark:text-purple-300">
                    {t('report.volumetryIncluded', 'Volumetry data will be included')}
                  </span>
                </div>
              )}

              {/* Error */}
              {generateMutation.isError && (
                <div data-testid="report-error" className="p-2 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 rounded text-xs text-red-700 dark:text-red-300">
                  {/* CAPA-008 (nothing_to_report), release 2026-10-25 (geometry_unreadable, lesion_table_failed) and the
                      tenth review of PR #78 (I16): the message of the server's error CODE, in the user's language */}
                  {errorMessage(generateMutation.error)}
                </div>
              )}

              {/* CAPA-014 (RC-066): what is removed before sending, and what is still sent */}
              <p
                data-testid="report-deidentification-note"
                className="text-[11px] leading-snug text-gray-500 dark:text-gray-400"
              >
                {t('report.deidentificationNote')}
              </p>

              {/* RC-160: why no report is requested */}
              {unsavedSegmentationWork && (
                <div data-testid="report-unsaved-segmentation" role="status"
                     className="p-2 bg-amber-50 dark:bg-amber-900/30 border border-amber-200 dark:border-amber-800 rounded text-xs text-amber-800 dark:text-amber-200">
                  {t('report.unsavedSegmentation', 'The open segmentation has changes that are not saved. Save it first: the report is written from the saved segmentation.')}
                </div>
              )}
              {missingLesionData && (
                <div data-testid="report-missing-lesion-data" role="alert"
                     className="p-2 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 rounded text-xs text-red-700 dark:text-red-300">
                  {t('report.missingLesionData', {
                    defaultValue: 'Lesion data missing: {{parts}} could not be read, so the report was not requested. Try again.',
                    parts: missingLesionData.map((m) => (m === 'lesion_analysis'
                      ? t('report.partLesionAnalysis', 'the lesion analysis')
                      : t('report.partDisAssessment', 'the DIS assessment'))).join(', '),
                  })}
                </div>
              )}

              {/* Generate button */}
              <button
                data-testid="report-generate-button"
                onClick={handleGenerate}
                disabled={generateMutation.isPending || unsavedSegmentationWork}
                className="w-full px-3 py-2 bg-amber-500 hover:bg-amber-600 disabled:bg-gray-300 dark:disabled:bg-gray-600 disabled:cursor-not-allowed text-white rounded-lg text-sm font-medium transition-colors flex items-center justify-center gap-2 shadow-sm"
              >
                {generateMutation.isPending ? (
                  <>
                    <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white" />
                    <span>{t('report.generating', 'Generating...')}</span>
                  </>
                ) : (
                  <>
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                    <span>{t('report.generate', 'Generate Report')}</span>
                  </>
                )}
              </button>
            </>
          )}

          {/* Report generated — compact summary */}
          {report && (
            <>
              {/* Success indicator */}
              <div className="bg-green-50 dark:bg-green-900/30 border border-green-200 dark:border-green-700/50 rounded-lg p-3 text-center">
                <svg className="w-6 h-6 text-green-500 dark:text-green-400 mx-auto mb-1.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                <p className="text-sm text-green-700 dark:text-green-300 font-medium">
                  {t('reportViewer.reportReady', 'Report generated successfully')}
                </p>
                <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                  {report.template_type.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')} | {report.language.toUpperCase()} | {report.processing_time_ms}ms
                </p>
              </div>

              {/* Action buttons */}
              <div className="space-y-1.5">
                <button
                  onClick={() => onReportGenerated?.(report)}
                  className="w-full px-3 py-2.5 bg-amber-500 hover:bg-amber-600 text-white rounded-lg text-sm font-medium transition-colors flex items-center justify-center gap-2 shadow-sm"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                  </svg>
                  {t('reportViewer.viewFullReport', 'View Full Report')}
                </button>
                <div className="flex gap-1.5">
                  <button
                    onClick={handleCopy}
                    className="flex-1 px-3 py-1.5 bg-white/60 dark:bg-gray-800/60 hover:bg-white dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 border border-gray-200/50 dark:border-gray-700/50 rounded text-xs transition-colors flex items-center justify-center gap-1"
                  >
                    {copied ? (
                      <>
                        <svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                        </svg>
                        {t('report.copied', 'Copied!')}
                      </>
                    ) : (
                      <>
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 5H6a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2v-1M8 5a2 2 0 002 2h2a2 2 0 002-2M8 5a2 2 0 012-2h2a2 2 0 012 2m0 0h2a2 2 0 012 2v3m2 4H10m0 0l3-3m-3 3l3 3" />
                        </svg>
                        {t('report.copy', 'Copy')}
                      </>
                    )}
                  </button>
                  <button
                    onClick={handleReset}
                    className="flex-1 px-3 py-1.5 bg-white/60 dark:bg-gray-800/60 hover:bg-white dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 border border-gray-200/50 dark:border-gray-700/50 rounded text-xs transition-colors"
                  >
                    {t('report.newReport', 'New Report')}
                  </button>
                </div>
              </div>
            </>
          )}
    </div>
  );
};

export default AIReportPanel;
