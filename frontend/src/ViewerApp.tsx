import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { toast, Toaster } from 'sonner';
import { motion } from 'framer-motion';
import AppHeader from './components/AppHeader';
import ImageViewer2D from './components/ImageViewer2D';
import ImageViewer3D from './components/ImageViewer3D';
import { MultiPanelViewer } from './components/MultiPanelViewer';
import ControlPanel from './components/ControlPanel';
import ViewerControls from './components/ViewerControls';
import LanguageSelector from './components/LanguageSelector';
import ThemeToggle from './components/ThemeToggle';
import { imagingAPI } from './api/imaging';
import { studyAPI } from './api/study';
import { useViewerStore } from './store/useViewerStore';
import { useViewerControls } from './hooks/useViewerControls';
import type { ImagingStudy, ImagingSeries, ImagingInstance } from './types';
import { ArrowLeft, Brain, FileImage, AlertCircle, Loader2, Puzzle, Upload, Eye, EyeOff, Plus, Trash2, ChevronDown, ChevronRight, FlaskConical, FileText, LayoutGrid, Columns2, Square, Link2, Unlink2, Map, ZoomIn, ZoomOut, RotateCw, Ruler, Triangle, Circle } from 'lucide-react';
import UserMenu from './components/UserMenu';
import { useAuth } from './contexts/AuthContext';
import { useTheme } from './contexts/ThemeContext';
import { segmentationAPI } from './api/segmentation';
import { usePatient } from './hooks/usePatients';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ReportViewerModal } from './components/ReportViewerModal';
import { AIReportPanel } from './components/AIReportPanel';
import { LesionDashboard } from './components/LesionDashboard';
import { MAGNIMSZoneMapPanel } from './components/MAGNIMSZoneMapPanel';
import { useSegmentationStore } from './store/useSegmentationStore';
import { useMultiViewerStore, type ViewerLayout } from './store/useMultiViewerStore';
import { autoAssignPanels, detectSequence } from './utils/sequenceDetection';
import { isPreprocessedInstance, multiPanelImages } from './utils/instanceClassification';
import { detectLabelPreset } from './utils/labelPresets';
import { buildSegmentationList } from './utils/segmentationList';
import { formatDate } from './utils/formatDate';
import { InstanceButton } from './components/viewer/InstanceButton';
import { SegmentationRow } from './components/viewer/SegmentationRow';
import { useActiveSliceInfo } from './hooks/useActiveSliceInfo';
import { confirmDiscardUnsavedWork } from './utils/unsavedWork';
import type { ReportResponse } from './types';

interface StudyInfo {
  study: ImagingStudy;
  series: ImagingSeries[];
  instances: ImagingInstance[];
}

/** Label ids 1-4 of a region-classified segmentation (the MAGNIMS regions the DIS rule reads). */
const MAGNIMS_REGION_NAMES = ['Periventricular', 'Juxtacortical', 'Infratentorial', 'Deep White Matter'];

/** Inline overlay toggle + opacity slider + label visibility for segmentation list items */
export function OverlayControls() {
  const { t } = useTranslation();
  const isOverlayVisible = useSegmentationStore((s) => s.isOverlayVisible);
  const setIsOverlayVisible = useSegmentationStore((s) => s.setIsOverlayVisible);
  const lesionOpacity = useSegmentationStore((s) => s.lesionOpacity);
  const setLesionOpacity = useSegmentationStore((s) => s.setLesionOpacity);
  const labels = useSegmentationStore((s) => s.activeSegmentation?.labels);
  const labelVisibility = useSegmentationStore((s) => s.labelVisibility);
  const toggleLabelVisibility = useSegmentationStore((s) => s.toggleLabelVisibility);
  // Release 2026-10-25 (review of PR #69, B1): mask values the label table does not name are drawn in the fallback
  // colour and announced here; the confirmation is refused while any exists.
  const maskLabelValues = useSegmentationStore((s) => s.maskLabelValues);
  const unlabelled = (maskLabelValues ?? []).filter((v) => v !== 0 && !(labels ?? []).some((l) => l.id === v));
  // Release 2026-10-25 (final check of PR #69, R2): on a classified segmentation (a classification record, and ids
  // 1-4 named as the MAGNIMS regions) the preset cannot be switched — "Default" redrew the regions with other names
  // and colours.
  const classificationRecord = useSegmentationStore((s) => s.currentSegmentation?.metadata?.analysis_data?.classification);
  const presetLocked = !!classificationRecord && MAGNIMS_REGION_NAMES.every(
    (name, i) => (labels ?? []).find((l) => l.id === i + 1)?.name === name);

  return (
    <div className="space-y-1.5 mb-2 p-1.5 rounded bg-gray-800/40">
      <div className="flex items-center justify-between">
        <label className="text-[10px] text-gray-300">{t('segmentation.showOverlay', 'Show Overlay')}</label>
        <button
          onClick={() => setIsOverlayVisible(!isOverlayVisible)}
          className={`relative w-8 h-4 rounded-full transition-colors ${isOverlayVisible ? 'bg-blue-600' : 'bg-gray-600'}`}
        >
          <span className={`absolute top-0.5 left-0.5 w-3 h-3 rounded-full bg-white shadow transition-transform ${isOverlayVisible ? 'translate-x-4' : 'translate-x-0'}`} />
        </button>
      </div>
      {isOverlayVisible && (
        <>
          <div>
            <div className="flex items-center justify-between mb-0.5">
              <label className="text-[10px] text-gray-400">{t('segmentation.lesionOpacity', 'Lesion opacity')}</label>
              <span className="text-[10px] text-gray-500">{Math.round(lesionOpacity * 100)}%</span>
            </div>
            <input
              type="range"
              min="0"
              max="100"
              value={Math.round(lesionOpacity * 100)}
              onChange={(e) => setLesionOpacity(Number(e.target.value) / 100)}
              className="w-full h-1 bg-gray-700 rounded-full appearance-none cursor-pointer accent-blue-500"
            />
          </div>
          {labels && labels.filter((l) => l.id !== 0).length > 0 && (
            <div className="space-y-1">
              <select
                value={detectLabelPreset(labels)}
                disabled={presetLocked}
                onChange={(e) => {
                  const preset = e.target.value;
                  if (presetLocked) return;
                  if (preset === 'default' || preset === 'magnims') {
                    useSegmentationStore.getState().setLabelPreset(preset as 'default' | 'magnims');
                  }
                }}
                className="w-full px-1.5 py-1 bg-gray-700 border border-gray-600 rounded text-[10px] text-white"
              >
                <option value="default">Default</option>
                <option value="magnims">MAGNIMS Regional</option>
                <option value="custom" disabled>Custom</option>
              </select>
              {presetLocked && (
                <p className="text-[9px] text-gray-400" data-testid="label-preset-locked">
                  {t('segmentation.presetLocked', 'Locked: a classified segmentation is drawn with its MAGNIMS region labels.')}
                </p>
              )}
            </div>
          )}
          {labels && labels.filter((l) => l.id !== 0).length > 0 && (
            <div className="space-y-0.5 max-h-28 overflow-y-auto">
              {labels.filter((l) => l.id !== 0).map((label) => {
                const visible = labelVisibility[label.id] !== false;
                return (
                  <button
                    key={label.id}
                    onClick={() => toggleLabelVisibility(label.id)}
                    className="w-full flex items-center gap-1.5 px-1 py-0.5 rounded hover:bg-gray-700/50 transition-colors"
                  >
                    <span
                      className="w-2.5 h-2.5 rounded-sm flex-shrink-0 border border-gray-600"
                      style={{ backgroundColor: visible ? label.color : 'transparent' }}
                    />
                    <span className={`text-[10px] truncate flex-1 text-left ${visible ? 'text-gray-200' : 'text-gray-500 line-through'}`}>
                      {label.name}
                    </span>
                    <Eye className={`w-2.5 h-2.5 flex-shrink-0 ${visible ? 'text-blue-400' : 'text-gray-600'}`} />
                  </button>
                );
              })}
            </div>
          )}
          {unlabelled.length > 0 && (
            <p className="text-[10px] text-fuchsia-300 bg-fuchsia-950/40 border border-fuchsia-700/50 rounded px-1.5 py-1"
               role="alert" data-testid="unlabelled-mask-values">
              {t('segmentation.unlabelledValues', {
                defaultValue: 'Mask value(s) {{values}} have no label in the label table: drawn in cyan. Reopen the segmentation to load its labels; it cannot be confirmed until every value has a label.',
                values: unlabelled.join(', '),
              }).replace('{{values}}', unlabelled.join(', '))}
            </p>
          )}
        </>
      )}
    </div>
  );
}

function ViewerApp() {
  const { t } = useTranslation();
  const { user, logout } = useAuth();
  const { theme } = useTheme();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const studyId = searchParams.get('studyId');

  const viewMode = useViewerStore((state) => state.viewMode);
  const openSeries = useViewerStore((state) => state.openSeries);
  // PRB-008: the study whose image was opened last (keep the slice only within one study).
  const openedStudyRef = useRef<string | null>(null);
  const setIsLoading = useViewerStore((state) => state.setIsLoading);
  const currentSeries = useViewerStore((state) => state.currentSeries);
  const setHierarchicalContext = useViewerStore((state) => state.setHierarchicalContext);
  const setAllFileIds = useViewerStore((state) => state.setAllFileIds);
  const setFileNames = useViewerStore((state) => state.setFileNames);
  const setCurrentSliceIndex = useViewerStore((state) => state.setCurrentSliceIndex);
  const currentSliceIndex = useViewerStore((state) => state.currentSliceIndex);
  const zoomLevel = useViewerStore((state) => state.zoomLevel);
  const setZoomLevel = useViewerStore((state) => state.setZoomLevel);
  const setPanOffset = useViewerStore((state) => state.setPanOffset);
  const measurementTool = useViewerStore((state) => state.measurementTool);
  const setMeasurementTool = useViewerStore((state) => state.setMeasurementTool);
  const triggerMeasurementClear = useViewerStore((state) => state.triggerMeasurementClear);

  // Unified slice info — reads from correct store based on single/multi panel mode
  const activeSlice = useActiveSliceInfo();

  const [selectedInstanceId, setSelectedInstanceId] = useState<string | null>(null);
  const [studyInfo, setStudyInfo] = useState<StudyInfo | null>(null);
  const [deletingSegId, setDeletingSegId] = useState<string | null>(null);
  const [expandedSegIds, setExpandedSegIds] = useState<Set<string>>(new Set());

  const queryClient = useQueryClient();
  const currentSegmentation = useSegmentationStore((s) => s.currentSegmentation);
  const activeSegmentation = useSegmentationStore((s) => s.activeSegmentation);
  const setCurrentSegmentation = useSegmentationStore((s) => s.setCurrentSegmentation);
  const setIsPaintMode = useSegmentationStore((s) => s.setIsPaintMode);
  const zoneMapVisible = useSegmentationStore((s) => s.zoneMapVisible);
  const isOverlayVisible = useSegmentationStore((s) => s.isOverlayVisible);

  const viewerControls = useViewerControls();
  const createSegmentationRef = useRef<(() => void) | null>(null);
  const segmentationUploadRef = useRef<HTMLInputElement>(null);
  const [reportToView, setReportToView] = useState<ReportResponse | null>(null);


  // Multi-panel viewer
  const multiLayout = useMultiViewerStore((s) => s.layout);
  const setMultiLayout = useMultiViewerStore((s) => s.setLayout);
  const syncSlice = useMultiViewerStore((s) => s.syncSlice);
  const setSyncSlice = useMultiViewerStore((s) => s.setSyncSlice);
  const activePanelId = useMultiViewerStore((s) => s.activePanelId);
  const assignInstance = useMultiViewerStore((s) => s.assignInstance);
  const autoAssign = useMultiViewerStore((s) => s.autoAssign);
  const isMultiPanel = multiLayout !== 'single';
  const [multiPanelSource, setMultiPanelSource] = useState<'originals' | 'preprocessed'>('originals');

  // Collapsible section states
  const [sectionsExpanded, setSectionsExpanded] = useState({
    originals: true,
    preprocessed: true,
    segmentations: true,
    experts: true,
  });
  const toggleSection = useCallback((key: 'originals' | 'preprocessed' | 'segmentations' | 'experts') => {
    setSectionsExpanded(prev => ({ ...prev, [key]: !prev[key] }));
  }, []);

  // MS Report panel dropdown
  const [reportPanelOpen, setReportPanelOpen] = useState(false);
  const reportPanelRef = useRef<HTMLDivElement>(null);

  // Close report panel when clicking outside
  useEffect(() => {
    if (!reportPanelOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (reportPanelRef.current && !reportPanelRef.current.contains(e.target as Node)) {
        setReportPanelOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [reportPanelOpen]);

  // Filter instances into groups: originals, preprocessed, masks (hidden).
  // Classification lives in utils/instanceClassification (pure + unit-tested).
  const originalInstances = useMemo(() =>
    studyInfo?.instances.filter(inst => {
      const fn = inst.original_filename || '';
      return !isPreprocessedInstance(fn);
    }) ?? [],
    [studyInfo?.instances]
  );

  const preprocessedInstances = useMemo(() =>
    studyInfo?.instances.filter(inst => isPreprocessedInstance(inst.original_filename || '')) ?? [],
    [studyInfo?.instances]
  );

  // Instances to use for multi-panel viewer (based on source toggle). PRB-007: falls back to the
  // other group when the chosen one is empty; shownMultiPanelSource is the group actually shown.
  const { source: shownMultiPanelSource, instances: multiPanelInstances } = useMemo(
    () => multiPanelImages(multiPanelSource, originalInstances, preprocessedInstances),
    [multiPanelSource, originalInstances, preprocessedInstances]
  );

  // Auto-assign panels when switching to multi-panel layout
  const handleLayoutChange = useCallback((layout: ViewerLayout) => {
    // RC-157: several panels unmount the single 2D view and the mask edited in it — asked first
    if (layout !== multiLayout && !confirmDiscardUnsavedWork()) return;
    setMultiLayout(layout);
    if (layout !== 'single' && multiPanelInstances.length > 0) {
      const assignments = autoAssignPanels(multiPanelInstances);
      autoAssign(assignments.map((a) => ({ instanceId: a.instance.id, sequence: a.sequence })));
    }
  }, [setMultiLayout, autoAssign, multiPanelInstances, multiLayout]);

  // Re-assign panels when source toggle changes
  const handleMultiPanelSourceChange = useCallback((source: 'originals' | 'preprocessed') => {
    setMultiPanelSource(source);
    const { instances } = multiPanelImages(source, originalInstances, preprocessedInstances); // PRB-007
    if (isMultiPanel && instances.length > 0) {
      const assignments = autoAssignPanels(instances);
      autoAssign(assignments.map((a) => ({ instanceId: a.instance.id, sequence: a.sequence })));
    }
  }, [autoAssign, isMultiPanel, originalInstances, preprocessedInstances]);

  // Collect all file_ids from all instances in the study
  const allFileIds = useMemo(() =>
    studyInfo?.instances.map(inst => inst.gcs_object_name).filter(Boolean) ?? [],
    [studyInfo?.instances]
  );

  // Fetch segmentations for ALL images in the study (not just current image)
  const { data: segmentationsData, isLoading: isLoadingSegmentations } = useQuery({
    queryKey: ['segmentations', 'study', studyId],
    queryFn: () => allFileIds.length > 0
      ? segmentationAPI.listSegmentationsByFileIds(allFileIds)
      : Promise.resolve([]),
    enabled: allFileIds.length > 0,
  });

  const segmentations = buildSegmentationList(
    segmentationsData,
    t('segmentation.defaultName', 'Segmentation'),
  );

  // Fetch patient info to display name in viewer
  const { data: patientData } = usePatient(studyInfo?.study.patient_id);

  // Load study data when studyId is present
  const { data: loadedStudyInfo, isLoading: isLoadingStudy, error: studyError } = useQuery({
    queryKey: ['study-viewer', studyId],
    queryFn: async (): Promise<StudyInfo | null> => {
      if (!studyId) return null;

      // Fetch study details and series list in parallel
      const [study, series] = await Promise.all([
        studyAPI.getById(studyId),
        studyAPI.listSeries(studyId),
      ]);

      // Fetch ALL series instances in parallel (instead of sequentially)
      const instanceArrays = await Promise.all(
        series.map(s => studyAPI.listInstances(s.id))
      );
      const instances = instanceArrays.flat();

      return { study, series, instances };
    },
    enabled: !!studyId,
    staleTime: 5 * 60 * 1000, // Cache for 5 minutes
  });

  // Update state when study data is loaded
  useEffect(() => {
    if (loadedStudyInfo) {
      setStudyInfo(loadedStudyInfo);

      // Set hierarchical context for segmentation
      const patientId = loadedStudyInfo.study.patient_id;
      const seriesId = loadedStudyInfo.series.length > 0 ? loadedStudyInfo.series[0].id : null;
      setHierarchicalContext(patientId, studyId, seriesId);

      // Set all file_ids for study-level segmentation queries
      const fileIds = loadedStudyInfo.instances
        .map(inst => inst.gcs_object_name)
        .filter(Boolean);
      setAllFileIds(fileIds);
      setFileNames(Object.fromEntries(loadedStudyInfo.instances
        .filter((inst) => inst.gcs_object_name && inst.original_filename)
        .map((inst) => [inst.gcs_object_name, inst.original_filename])));

      // Auto-select first instance if available
      if (loadedStudyInfo.instances.length > 0 && !selectedInstanceId) {
        const firstInstance = loadedStudyInfo.instances[0];
        setSelectedInstanceId(firstInstance.id);
      }
    }
  }, [loadedStudyInfo, selectedInstanceId, studyId, setHierarchicalContext]);

  // Load image when instance is selected
  const { refetch: loadImage, isLoading: isLoadingImage } = useQuery({
    queryKey: ['image', selectedInstanceId],
    queryFn: async () => {
      if (!selectedInstanceId || !studyInfo) return null;

      // Find the selected instance to get its gcs_object_name
      const selectedInstance = studyInfo.instances.find(
        (inst) => inst.id === selectedInstanceId
      );
      if (!selectedInstance) {
        console.error('Instance not found:', selectedInstanceId);
        return null;
      }

      setIsLoading(true);
      toast.loading(t('viewer.loadingImage'), { id: 'loading-image' });

      try {
        // Use the GCS object path to load the image
        const result = await imagingAPI.processImage(selectedInstance.gcs_object_name, 0, 500);
        // Add the file_id to the result so 3D viewer can use it
        const resultWithFileId = { ...result, file_id: selectedInstance.gcs_object_name };
        // PRB-008: opens on the middle slice, or keeps the slice for an image of the same size
        // in the same study (utils/sliceOnOpen.ts) - never on the blank slice 1 by default.
        openSeries(resultWithFileId, { sameStudy: openedStudyRef.current === studyId });
        openedStudyRef.current = studyId;
        toast.success(t('viewer.imageLoadSuccess'), { id: 'loading-image' });
        return resultWithFileId;
      } catch (error) {
        toast.error(t('viewer.imageLoadFailed'), { id: 'loading-image' });
        console.error(error);
        return null;
      } finally {
        setIsLoading(false);
      }
    },
    enabled: false,
    staleTime: 10 * 60 * 1000, // Cache images for 10 minutes
  });

  // Load image when selectedInstanceId changes
  useEffect(() => {
    if (selectedInstanceId) {
      loadImage();
    }
  }, [selectedInstanceId, loadImage]);

  // Auto-load zone map when a lesion segmentation references one via analysis_data.
  // Zone map loading via sidebar click is handled by handleToggleZoneMap (independent).
  useEffect(() => {
    const segId = currentSegmentation?.segmentation_id;
    if (!segId) return;
    // Skip if current segmentation IS the zone map (handled by handleToggleZoneMap)
    if (currentSegmentation?.metadata?.description === 'MAGNIMS Zone Map') return;

    const zoneMapSegId = currentSegmentation?.metadata?.analysis_data?.zone_map_seg_id;
    if (!zoneMapSegId) return;
    if (useSegmentationStore.getState().zoneMapSegId === zoneMapSegId) return;

    segmentationAPI.loadZoneMapMask(zoneMapSegId)
      .then(({ mask, depth, height, width }) => {
        useSegmentationStore.getState().setZoneMap(zoneMapSegId, mask, { depth, height, width });
      })
      .catch(() => {
        console.warn('[ViewerApp] Referenced zone map not found');
      });
  }, [currentSegmentation?.segmentation_id, currentSegmentation?.metadata?.analysis_data?.zone_map_seg_id]);

  const handleBack = useCallback(() => {
    if (!confirmDiscardUnsavedWork()) return;   // RC-157
    if (studyInfo?.study.patient_id) {
      navigate(`/app/patients/${studyInfo.study.patient_id}`);
    } else {
      navigate('/app');
    }
  }, [navigate, studyInfo]);

  const handleSelectInstance = (instanceId: string) => {
    if (isMultiPanel) {
      // In multi-panel mode: assign the clicked image to the active (focused) panel
      const instance = studyInfo?.instances.find(i => i.id === instanceId);
      const sequence = instance ? detectSequence(instance.original_filename || '') : 'unknown';
      assignInstance(activePanelId, instanceId, sequence);
    } else {
      // In single panel mode: load the image normally. RC-157: the 2D view is unmounted while the image loads and the
      // mask being edited goes with it — asked first when it has unsaved work.
      if (instanceId !== selectedInstanceId && !confirmDiscardUnsavedWork()) return;
      setSelectedInstanceId(instanceId);
    }
  };

  // Handle opening/loading an existing segmentation (toggle: click again to deactivate)
  const handleOpenSegmentation = useCallback(async (segmentation: { id: string; name: string; fileId?: string }) => {
    // RC-157 (PRB-037 item 2): closing the open segmentation or opening another one replaces the mask being edited
    if (!confirmDiscardUnsavedWork()) return;
    // Toggle off if clicking the already-active segmentation
    if (currentSegmentation?.segmentation_id === segmentation.id) {
      setCurrentSegmentation(null);
      viewerControls.setSegmentationMode(false);
      return;
    }

    // Release 2026-10-25 (review of PR #69, B1): open from the SERVER, every time. The sidebar list is fetched once
    // and is not refreshed by the region classification, so opening (or reopening) from it seeded the drawn labels
    // with the labels from before the classification while the mask held regions 1-4 (lesions 2-4 not drawn).
    let fullSeg;
    try {
      fullSeg = await segmentationAPI.getSegmentation(segmentation.id);
    } catch (error) {
      console.error('[ViewerApp] Segmentation could not be read from the server:', error);
      toast.error(t('viewer.segmentationOpenFailed', 'The segmentation could not be read from the server; it was not opened.'));
      return;
    }
    if (!fullSeg) return;

    // RC-159 (PRB-037 item 3): a segmentation is drawn on the image it was made on — its file_id. It was opened over
    // whatever image was shown (or the first preprocessed one), and drawn and painted there, misplaced.
    const ownImage = studyInfo?.instances.find((inst) => inst.gcs_object_name === fullSeg.file_id);
    if (ownImage) {
      if (ownImage.id !== selectedInstanceId) setSelectedInstanceId(ownImage.id);
    } else {
      toast.warning(t('viewer.segmentationImageNotInStudy',
        'The image this segmentation was drawn on is not in this study; it is not drawn over another image.'));
    }

    setCurrentSegmentation(fullSeg);
    // Activate segmentation mode
    viewerControls.setSegmentationMode(true);
    toast.success(t('viewer.segmentationLoaded', `Segmentation "${segmentation.name}" loaded`));
  }, [viewerControls, t, setCurrentSegmentation, currentSegmentation, studyInfo, selectedInstanceId]);

  // Toggle expand/collapse for a segmentation item's info panel
  const toggleSegExpanded = useCallback((segId: string) => {
    setExpandedSegIds((prev) => {
      const next = new Set(prev);
      if (next.has(segId)) next.delete(segId);
      else next.add(segId);
      return next;
    });
  }, []);

  // Handle clicking MAGNIMS Zone Map — independent from lesion segmentations.
  // Does NOT set currentSegmentation; only loads zone map into its own store fields.
  const handleToggleZoneMap = useCallback((seg: { id: string; name: string }) => {
    toggleSegExpanded(seg.id);
    // Load zone map mask into independent store fields (if not already loaded)
    const store = useSegmentationStore.getState();
    if (store.zoneMapSegId === seg.id) {
      // Already loaded — just toggle visibility
      store.toggleZoneMapVisibility();
      return;
    }
    // First time — load from server
    segmentationAPI.loadZoneMapMask(seg.id)
      .then(({ mask, depth, height, width }) => {
        useSegmentationStore.getState().setZoneMap(seg.id, mask, { depth, height, width });
        useSegmentationStore.setState({ zoneMapVisible: true });
      })
      .catch(() => {
        console.warn('[ViewerApp] Zone map mask not found');
      });
  }, [toggleSegExpanded]);

  // Handle upload segmentation file
  const handleUploadSegmentation = useCallback(() => {
    segmentationUploadRef.current?.click();
  }, []);

  const handleSegmentationFileChange = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    // IMPORTANT (Class C integrity): mask import is NOT implemented — there is no
    // segmentationAPI.importSegmentation endpoint. Previously this stub fired a
    // fake `toast.success('uploaded successfully')` after a setTimeout, reporting a
    // clinical data-entry action that never happened (IEC 62304 truthful-UI / FDA
    // human-factors violation). Until a real import round-trip exists, report the
    // true state — never a false success. The Upload button is also disabled below.
    if (segmentationUploadRef.current) {
      segmentationUploadRef.current.value = '';
    }
    if (!file) return;
    toast.error(
      t('viewer.segmentationImportUnavailable', 'Importing a segmentation is not available yet — nothing was uploaded.'),
      { id: 'upload-seg' },
    );
  }, [t]);

  // Handle deleting a segmentation
  const handleDeleteSegmentation = useCallback(async (segId: string, segName: string, e: React.MouseEvent) => {
    e.stopPropagation(); // Don't trigger the open handler
    if (!confirm(t('viewer.confirmDeleteSegmentation', `Delete segmentation "${segName}"?`))) return;

    setDeletingSegId(segId);
    try {
      await segmentationAPI.deleteSegmentation(segId);
      // If the deleted one was active, clear it
      if (currentSegmentation?.segmentation_id === segId) {
        setCurrentSegmentation(null);
        viewerControls.setSegmentationMode(false);
      }
      queryClient.invalidateQueries({ queryKey: ['segmentations', 'study', studyId] });
      toast.success(t('viewer.segmentationDeleted', 'Segmentation deleted'));
    } catch (error) {
      console.error('[ViewerApp] Failed to delete segmentation:', error);
      toast.error(t('viewer.segmentationDeleteFailed', 'Failed to delete segmentation'));
    } finally {
      setDeletingSegId(null);
    }
  }, [currentSegmentation, setCurrentSegmentation, viewerControls, queryClient, studyId, t]);

  // Handle create new segmentation (activates segmentation mode and creates segmentation)
  const handleCreateSegmentation = useCallback(() => {
    if (!currentSeries) {
      toast.error(t('viewer.noImageLoaded', 'Load an image first'));
      return;
    }
    // RC-157 (PRB-037 item 2): a new segmentation replaces the open one — asked first when it has unsaved work
    if (!confirmDiscardUnsavedWork()) return;
    // First enable segmentation mode
    viewerControls.setSegmentationMode(true);
    // Auto-enable paint mode for new segmentations (user wants to start drawing)
    setIsPaintMode(true);
    // Then trigger segmentation creation
    if (createSegmentationRef.current) {
      createSegmentationRef.current();
      toast.info(t('viewer.segmentationModeActivated', 'Segmentation mode activated. Use the drawing tools.'));
    } else {
      toast.error(t('viewer.segmentationCreationFailed', 'Failed to create segmentation'));
    }
  }, [viewerControls, t, currentSeries, setIsPaintMode]);

  // No study ID provided
  if (!studyId) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center" style={{ background: '#08090C' }}>
        <AlertCircle className="w-16 h-16 text-amber-500 mb-4" />
        <h2 className="text-xl font-bold text-white mb-2">
          {t('viewer.noStudySelected', 'No study selected')}
        </h2>
        <p className="text-gray-400 mb-4 text-center max-w-md">
          {t('viewer.selectStudyDescription', 'Select a patient and upload an MRI study to view it.')}
        </p>
        <button
          onClick={() => navigate('/app')}
          className="flex items-center bg-blue-600 hover:bg-blue-700 text-white transition-colors"
          style={{ height: 36, gap: 6, padding: '0 14px', borderRadius: 6, fontSize: 13, fontWeight: 500 }}
        >
          <ArrowLeft className="w-4 h-4" />
          {t('viewer.goToPatients', 'Go to Patients')}
        </button>
      </div>
    );
  }

  // Loading study
  if (isLoadingStudy) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center" style={{ background: '#08090C' }}>
        <motion.div
          animate={{ rotate: 360 }}
          transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
          className="border-2 border-gray-700 border-t-blue-500 rounded-full mb-4"
          style={{ width: 36, height: 36 }}
        />
        <p className="text-gray-400">{t('viewer.loadingStudy', 'Loading study...')}</p>
      </div>
    );
  }

  // Study error or not found
  if (studyError || (!isLoadingStudy && !studyInfo)) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center" style={{ background: '#08090C' }}>
        <AlertCircle className="w-16 h-16 text-red-500 mb-4" />
        <h2 className="text-xl font-bold text-white mb-2">
          {t('viewer.studyNotFound', 'Study not found')}
        </h2>
        <p className="text-gray-400 mb-4">
          {t('viewer.studyNotFoundDescription', 'The requested study does not exist or you do not have access.')}
        </p>
        <button
          onClick={() => navigate('/app')}
          className="flex items-center bg-blue-600 hover:bg-blue-700 text-white transition-colors"
          style={{ height: 36, gap: 6, padding: '0 14px', borderRadius: 6, fontSize: 13, fontWeight: 500 }}
        >
          <ArrowLeft className="w-4 h-4" />
          {t('common.goBack', 'Go Back')}
        </button>
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col" style={{ background: '#08090C' }}>

      {/* Header — AppHeader with breadcrumbs (same as all other pages) */}
      <AppHeader
        breadcrumbs={[
          { label: t('nav.home', 'Home'), path: '/app' },
          { label: t('patients.title', 'Patients'), path: '/app/patients' },
          ...(patientData ? [{ label: patientData.full_name, path: `/app/patients/${patientData.id}` }] : []),
          { label: studyInfo?.study.study_description || studyInfo?.study.modality || t('viewer.title', 'Viewer') },
        ]}
        confirmLeave={confirmDiscardUnsavedWork}   // RC-168: the header's links ask like handleBack (RC-157)
      />

      {/* Main Content */}
      <div className="relative z-0 flex-1 flex overflow-hidden">
        {/* Study Info & Controls - Left Sidebar */}
        <motion.div
          initial={{ x: -300, opacity: 0 }}
          animate={{ x: 0, opacity: 1 }}
          transition={{ duration: 0.5, delay: 0.1 }}
          className="w-72 flex-shrink-0 flex flex-col border-r border-gray-700 overflow-hidden"
          style={{ background: '#0E1014' }}
        >
          {/* Study Info — DS: labels 11px UPPERCASE, values 12px */}
          <div className="border-b border-gray-700" style={{ padding: '8px 12px' }}>
            <div className="flex items-center" style={{ gap: 6, marginBottom: 8 }}>
              <FileImage style={{ width: 16, height: 16, color: '#60A5FA' }} />
              <span style={{ fontSize: 14, fontWeight: 600, color: '#F9FAFB' }}>
                {t('viewer.studyInfo', 'Study Info')}
              </span>
            </div>
            {studyInfo && (
              <div className="grid grid-cols-2" style={{ gap: 8 }}>
                <div>
                  <div style={{ fontSize: 11, color: '#767E8E', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 2 }}>
                    {t('study.modality', 'Modality')}
                  </div>
                  <div style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2' }}>{studyInfo.study.modality}</div>
                </div>
                <div>
                  <div style={{ fontSize: 11, color: '#767E8E', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 2 }}>
                    {t('study.studyDate', 'Date')}
                  </div>
                  <div style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2' }}>{formatDate(studyInfo.study.study_date)}</div>
                </div>
                <div>
                  <div style={{ fontSize: 11, color: '#767E8E', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 2 }}>
                    {t('study.series', 'Series')}
                  </div>
                  <div style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2' }}>{studyInfo.series.length}</div>
                </div>
                <div>
                  <div style={{ fontSize: 11, color: '#767E8E', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 2 }}>
                    {t('study.images', 'Images')}
                  </div>
                  <div style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2' }}>{originalInstances.length + preprocessedInstances.length}</div>
                </div>
              </div>
            )}
          </div>

          {/* Scrollable content: 3 collapsible sections */}
          <div className="flex-1 overflow-y-auto min-h-0">

            {/* Section 1: Original Images */}
            {originalInstances.length > 0 && (
              <div className="border-b border-gray-700">
                <button
                  onClick={() => toggleSection('originals')}
                  className="w-full flex items-center justify-between hover:bg-gray-800 transition-colors"
                  style={{ padding: '8px 12px' }}
                >
                  <div className="flex items-center" style={{ gap: 6 }}>
                    <FileImage style={{ width: 16, height: 16, color: '#60A5FA' }} />
                    <span style={{ fontSize: 14, fontWeight: 600, color: '#F9FAFB' }}>
                      {t('viewer.originalImages', 'Originals')}
                    </span>
                    <span style={{ fontSize: 10, fontWeight: 500, padding: '1px 6px', borderRadius: 4, background: 'rgba(30,64,175,0.2)', color: '#60A5FA' }}>
                      {originalInstances.length}
                    </span>
                  </div>
                  {sectionsExpanded.originals ? (
                    <ChevronDown style={{ width: 14, height: 14, color: '#767E8E' }} />
                  ) : (
                    <ChevronRight style={{ width: 14, height: 14, color: '#767E8E' }} />
                  )}
                </button>
                {sectionsExpanded.originals && (
                  <div className="px-3 pb-3 space-y-1">
                    {originalInstances.map((instance) => (
                      <InstanceButton
                        key={instance.id}
                        instance={instance}
                        selected={selectedInstanceId === instance.id}
                        onSelect={handleSelectInstance}
                        variant="original"
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Section 2: Preprocessed Images */}
            {preprocessedInstances.length > 0 && (
              <div className="border-b border-gray-700">
                <button
                  onClick={() => toggleSection('preprocessed')}
                  className="w-full flex items-center justify-between hover:bg-gray-800 transition-colors"
                  style={{ padding: '8px 12px' }}
                >
                  <div className="flex items-center" style={{ gap: 6 }}>
                    <FlaskConical style={{ width: 16, height: 16, color: '#2DD4BF' }} />
                    <span style={{ fontSize: 14, fontWeight: 600, color: '#F9FAFB' }}>
                      {t('viewer.preprocessedImages', 'Preprocessed')}
                    </span>
                    <span style={{ fontSize: 10, fontWeight: 500, padding: '1px 6px', borderRadius: 4, background: 'rgba(13,148,136,0.2)', color: '#2DD4BF' }}>
                      {preprocessedInstances.length}
                    </span>
                  </div>
                  {sectionsExpanded.preprocessed ? (
                    <ChevronDown style={{ width: 14, height: 14, color: '#767E8E' }} />
                  ) : (
                    <ChevronRight style={{ width: 14, height: 14, color: '#767E8E' }} />
                  )}
                </button>
                {sectionsExpanded.preprocessed && (
                  <div className="px-3 pb-3 space-y-1">
                    {preprocessedInstances.map((instance) => (
                      <InstanceButton
                        key={instance.id}
                        instance={instance}
                        selected={selectedInstanceId === instance.id}
                        onSelect={handleSelectInstance}
                        variant="preprocessed"
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Section 3: Segmentations */}
            <div className="border-b border-gray-700">
              <button
                onClick={() => toggleSection('segmentations')}
                className="w-full flex items-center justify-between hover:bg-gray-800 transition-colors"
                style={{ padding: '8px 12px' }}
              >
                <div className="flex items-center" style={{ gap: 6 }}>
                  <Puzzle style={{ width: 16, height: 16, color: '#A78BFA' }} />
                  <span style={{ fontSize: 14, fontWeight: 600, color: '#F9FAFB' }}>
                    {t('viewer.segmentations', 'Segmentations')}
                  </span>
                  <span style={{
                    fontSize: 10, fontWeight: 500, padding: '1px 6px', borderRadius: 4,
                    background: segmentations.length > 0 ? 'rgba(139,92,246,0.2)' : 'rgba(75,85,99,0.3)',
                    color: segmentations.length > 0 ? '#A78BFA' : '#96A0B0',
                  }}>
                    {segmentations.length}
                  </span>
                </div>
                {sectionsExpanded.segmentations ? (
                  <ChevronDown className="w-4 h-4 text-gray-400" />
                ) : (
                  <ChevronRight className="w-4 h-4 text-gray-400" />
                )}
              </button>
              {sectionsExpanded.segmentations && (
                <div style={{ padding: '4px 12px 12px' }}>
                  {/* Action Buttons — L5 outline (functional controls in sidebar) */}
                  <div className="grid grid-cols-2" style={{ gap: 4, marginBottom: 8 }}>
                    <button
                      onClick={handleCreateSegmentation}
                      disabled={!currentSeries}
                      className="flex items-center justify-center border border-gray-600 text-gray-300 hover:bg-gray-700 disabled:opacity-40 transition-colors"
                      style={{ height: 28, gap: 4, borderRadius: 6, fontSize: 12, fontWeight: 500 }}
                      aria-label={t('viewer.createSegmentation', 'Create new segmentation')} title={t('viewer.createSegmentation', 'Create new segmentation')}
                    >
                      <Plus style={{ width: 12, height: 12 }} />
                      {t('viewer.create', 'Create')}
                    </button>
                    <button
                      onClick={handleUploadSegmentation}
                      disabled
                      className="flex items-center justify-center border border-gray-600 text-gray-500 cursor-not-allowed opacity-50 transition-colors"
                      style={{ height: 28, gap: 4, borderRadius: 6, fontSize: 12, fontWeight: 500 }}
                      aria-label={t('viewer.uploadSegmentationSoon', 'Import segmentation (coming soon)')}
                      title={t('viewer.uploadSegmentationSoon', 'Import segmentation (coming soon)')}
                    >
                      <Upload style={{ width: 12, height: 12 }} />
                      {t('viewer.upload', 'Upload')}
                    </button>
                    <input
                      ref={segmentationUploadRef}
                      type="file"
                      accept=".nii,.nii.gz,.nrrd,.seg.nrrd"
                      className="hidden"
                      onChange={handleSegmentationFileChange}
                    />
                  </div>

                  {/* Segmentations List */}
                  {isLoadingSegmentations ? (
                    <div className="flex items-center justify-center py-2">
                      <Loader2 className="w-4 h-4 text-purple-500 animate-spin" />
                    </div>
                  ) : segmentations.length === 0 ? (
                    <p className="text-xs text-gray-500 text-center py-1">
                      {t('viewer.noSegmentations', 'No segmentations')}
                    </p>
                  ) : (
                    <div className="space-y-1.5">
                      {segmentations.map((seg) => {
                        const isZoneMap = seg.name === 'MAGNIMS Zone Map';
                        const isActive = currentSegmentation?.segmentation_id === seg.id || activeSegmentation?.id === seg.id;
                        const isExpanded = expandedSegIds.has(seg.id);
                        const isDeleting = deletingSegId === seg.id;
                        const isSaved = !seg.id.startsWith('local-');

                        if (isZoneMap) {
                          // --- MAGNIMS Zone Map: independent layer, NOT tied to currentSegmentation ---
                          return (
                            <div key={seg.id}>
                              <SegmentationRow
                                name={seg.name}
                                icon={Map}
                                accent="emerald"
                                highlighted={isExpanded}
                                expanded={isExpanded}
                                overlayOn={zoneMapVisible}
                                isDeleting={isDeleting}
                                onRowClick={() => handleToggleZoneMap(seg)}
                                onToggleOverlay={(e) => {
                                  e.stopPropagation();
                                  useSegmentationStore.getState().toggleZoneMapVisibility();
                                }}
                                onDelete={(e) => handleDeleteSegmentation(seg.id, seg.name, e)}
                              />
                              {isExpanded && isSaved && (
                                <div className="ml-2 mt-1 mb-1 border-l-2 border-emerald-600/30 pl-2">
                                  <MAGNIMSZoneMapPanel fileId={currentSeries?.file_id} />
                                </div>
                              )}
                            </div>
                          );
                        }

                        // --- Regular segmentation (Expert Rater, Brain Extraction, etc.) ---
                        return (
                          <div key={seg.id}>
                            <SegmentationRow
                              name={seg.name}
                              icon={Puzzle}
                              accent="purple"
                              origin={seg.origin}
                              highlighted={isActive}
                              expanded={isExpanded}
                              overlayOn={isActive && isOverlayVisible}
                              isDeleting={isDeleting}
                              onRowClick={() => {
                                handleOpenSegmentation(seg);
                                // Auto-expand on activate, collapse on deactivate
                                if (isActive) {
                                  setExpandedSegIds((prev) => { const n = new Set(prev); n.delete(seg.id); return n; });
                                } else {
                                  setExpandedSegIds((prev) => new Set(prev).add(seg.id));
                                }
                              }}
                              onToggleOverlay={(e) => {
                                e.stopPropagation();
                                if (isActive) {
                                  useSegmentationStore.getState().setIsOverlayVisible(!isOverlayVisible);
                                } else {
                                  handleOpenSegmentation(seg);
                                  setExpandedSegIds((prev) => new Set(prev).add(seg.id));
                                }
                              }}
                              onDelete={(e) => handleDeleteSegmentation(seg.id, seg.name, e)}
                            />
                            {isExpanded && isSaved && (
                              <div className="ml-2 mt-1 mb-1 border-l-2 border-cyan-600/30 pl-2">
                                {/* Overlay controls inline */}
                                <OverlayControls />
                                {/* PRB-003 (review of PR #68, finding 10): a failure of the lesion panel must not
                                    take the viewer down. */}
                                <ErrorBoundary name="LesionDashboard">
                                <LesionDashboard
                                  segmentationId={seg.id}
                                  onNavigateToSlice={(idx) => activeSlice.setSliceIndex(idx)}
                                  sourceFileId={seg.fileId}
                                  studyInstances={studyInfo?.instances}
                                />
                                </ErrorBoundary>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>

          </div>

          {/* Viewer Controls */}
          {currentSeries && (
            <motion.div
              initial={{ y: 100, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              transition={{ duration: 0.5, delay: 0.3 }}
              className="border-t border-gray-700 overflow-y-auto max-h-[35vh] flex-shrink-0"
              style={{ padding: 8 }}
            >
              <ErrorBoundary name="ViewerControls">
                <ViewerControls
                  {...viewerControls}
                  viewMode={viewMode}
                  onNavigateToSlice={(idx) => activeSlice.setSliceIndex(idx)}
                />
              </ErrorBoundary>
            </motion.div>
          )}
        </motion.div>

        {/* Viewer - Center (main content target for the WCAG 2.4.1 skip link) */}
        <motion.div
          id="main-content"
          tabIndex={-1}
          initial={{ scale: 0.9, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ duration: 0.5, delay: 0.2 }}
          // RC-023 (CAPA-010): a flex column, so the viewport below takes the height LEFT by
          // the toolbar. It was a block with the toolbar on top of an `h-full` viewport, which
          // pushed the bottom of the viewport (the laterality caveat and the bottom of the
          // image) under the overflow-hidden frame.
          className="flex flex-1 flex-col"
        >
          {/* Viewer Toolbar — centered bar with all controls */}
          {viewMode === '2d' && currentSeries && (
            <div className="flex items-center justify-center" style={{ padding: '8px 0' }}>
              <div className="flex items-center border border-gray-700" style={{ background: '#161922', borderRadius: 8, padding: 4, gap: 4 }}>
                {/* Layout buttons (only when multiple images) */}
                {(originalInstances.length > 1 || preprocessedInstances.length > 1) && (
                  <>
                    <button onClick={() => handleLayoutChange('single')}
                      className={`flex items-center justify-center transition-colors ${multiLayout === 'single' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                      style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('layout.single', 'Single')} title={t('layout.single', 'Single')}>
                      <Square style={{ width: 14, height: 14 }} />
                    </button>
                    <button onClick={() => handleLayoutChange('1x2')}
                      className={`flex items-center justify-center transition-colors ${multiLayout === '1x2' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                      style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('layout.sideBySide', '1x2')} title={t('layout.sideBySide', '1x2')}>
                      <Columns2 style={{ width: 14, height: 14 }} />
                    </button>
                    <button onClick={() => handleLayoutChange('2x2')}
                      className={`flex items-center justify-center transition-colors ${multiLayout === '2x2' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                      style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('layout.grid', '2x2')} title={t('layout.grid', '2x2')}>
                      <LayoutGrid style={{ width: 14, height: 14 }} />
                    </button>
                    {isMultiPanel && (
                      <>
                        <div style={{ width: 1, height: 20, background: '#232833' }} />
                        <button onClick={() => setSyncSlice(!syncSlice)}
                          className={`flex items-center justify-center transition-colors ${syncSlice ? 'bg-green-600 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                          style={{ width: 28, height: 28, borderRadius: 6 }}
                          aria-label={syncSlice ? 'Sync: ON' : 'Sync: OFF'} title={syncSlice ? 'Sync: ON' : 'Sync: OFF'}>
                          {syncSlice ? <Link2 style={{ width: 14, height: 14 }} /> : <Unlink2 style={{ width: 14, height: 14 }} />}
                        </button>
                        {preprocessedInstances.length > 0 && (
                          <button onClick={() => handleMultiPanelSourceChange(shownMultiPanelSource === 'originals' ? 'preprocessed' : 'originals')}
                            // PRB-007: names the group actually shown; nothing to switch to without originals.
                            disabled={originalInstances.length === 0}
                            title={originalInstances.length === 0 ? t('layout.onlyPreprocessed', 'This study has preprocessed images only') : undefined}
                            className={`flex items-center transition-colors disabled:cursor-default ${shownMultiPanelSource === 'preprocessed' ? 'bg-teal-600 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                            style={{ height: 28, gap: 4, padding: '0 8px', borderRadius: 6, fontSize: 12, fontWeight: 500 }}>
                            {shownMultiPanelSource === 'preprocessed' ? <FlaskConical style={{ width: 14, height: 14 }} /> : <FileImage style={{ width: 14, height: 14 }} />}
                            {shownMultiPanelSource === 'preprocessed' ? 'Preproc' : 'Original'}
                          </button>
                        )}
                      </>
                    )}
                    <div style={{ width: 1, height: 20, background: '#232833' }} />
                  </>
                )}

                {/* Slice info + slider — reads from active panel in multi-panel mode */}
                <span className="font-mono" style={{ fontSize: 12, fontWeight: 500, color: '#E7EBF2', padding: '0 4px' }}>
                  {activeSlice.sliceIndex + 1}/{activeSlice.totalSlices}
                </span>
                <input
                  type="range"
                  min="0"
                  max={Math.max(0, activeSlice.totalSlices - 1)}
                  value={activeSlice.sliceIndex}
                  onChange={(e) => activeSlice.setSliceIndex(parseInt(e.target.value))}
                  className="h-1 bg-gray-700 rounded-full appearance-none cursor-pointer accent-blue-500"
                  style={{ width: 120 }}
                />

                <div style={{ width: 1, height: 20, background: '#232833' }} />

                {/* Zoom controls */}
                <button onClick={() => setZoomLevel(Math.max(0.25, zoomLevel / 1.2))}
                  className="flex items-center justify-center text-gray-400 hover:bg-gray-700 transition-colors"
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('viewer.zoomOut', 'Zoom Out')} title={t('viewer.zoomOut', 'Zoom Out')}>
                  <ZoomOut style={{ width: 14, height: 14 }} />
                </button>
                <span className="font-mono" style={{ fontSize: 11, color: '#96A0B0', padding: '0 2px', minWidth: 36, textAlign: 'center' }}>
                  {(zoomLevel * 100).toFixed(0)}%
                </span>
                <button onClick={() => setZoomLevel(Math.min(20, zoomLevel * 1.2))}
                  className="flex items-center justify-center text-gray-400 hover:bg-gray-700 transition-colors"
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('viewer.zoomIn', 'Zoom In')} title={t('viewer.zoomIn', 'Zoom In')}>
                  <ZoomIn style={{ width: 14, height: 14 }} />
                </button>
                <button onClick={() => { setZoomLevel(1); setPanOffset({ x: 0, y: 0 }); }}
                  className="flex items-center justify-center text-gray-400 hover:bg-gray-700 transition-colors"
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('viewer.resetView', 'Reset')} title={t('viewer.resetView', 'Reset')}>
                  <RotateCw style={{ width: 14, height: 14 }} />
                </button>

                <div style={{ width: 1, height: 20, background: '#232833' }} />

                {/* Measurement tools */}
                <button onClick={() => setMeasurementTool(measurementTool === 'ruler' ? null : 'ruler')}
                  className={`flex items-center justify-center transition-colors ${measurementTool === 'ruler' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label="Ruler" title="Ruler">
                  <Ruler style={{ width: 14, height: 14 }} />
                </button>
                <button onClick={() => setMeasurementTool(measurementTool === 'angle' ? null : 'angle')}
                  className={`flex items-center justify-center transition-colors ${measurementTool === 'angle' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label="Angle" title="Angle">
                  <Triangle style={{ width: 14, height: 14 }} />
                </button>
                <button onClick={() => setMeasurementTool(measurementTool === 'ellipse' ? null : 'ellipse')}
                  className={`flex items-center justify-center transition-colors ${measurementTool === 'ellipse' ? 'bg-gray-700 text-white' : 'text-gray-400 hover:bg-gray-700'}`}
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label="ROI" title="ROI">
                  <Circle style={{ width: 14, height: 14 }} />
                </button>
                <button onClick={triggerMeasurementClear}
                  className="flex items-center justify-center text-gray-400 hover:text-red-400 hover:bg-red-900/30 transition-colors"
                  style={{ width: 28, height: 28, borderRadius: 6 }} aria-label={t('viewer.clearMeasurements', 'Clear measurements')} title={t('viewer.clearMeasurements', 'Clear measurements')}>
                  <Trash2 style={{ width: 14, height: 14 }} />
                </button>
              </div>
            </div>
          )}

          <div className="min-h-0 flex-1 overflow-hidden" style={{ background: '#000' }}>
            {isLoadingImage && !isMultiPanel ? (
              <div className="h-full flex flex-col items-center justify-center">
                <Loader2 className="animate-spin" style={{ width: 36, height: 36, color: '#60A5FA', marginBottom: 8 }} />
                <p style={{ fontSize: 13, color: '#96A0B0' }}>{t('viewer.loadingImage')}</p>
              </div>
            ) : isMultiPanel && viewMode === '2d' ? (
              <ErrorBoundary name="MultiPanelViewer">
                <MultiPanelViewer
                  instances={[...originalInstances, ...preprocessedInstances]}
                  patientName={patientData?.full_name}
                  patientMRN={patientData?.mrn}
                  studyDescription={studyInfo?.study.study_description}
                />
              </ErrorBoundary>
            ) : viewMode === '2d' ? (
              <ErrorBoundary name="ImageViewer2D">
                <ImageViewer2D
                  viewerControls={viewerControls}
                  createSegmentationRef={createSegmentationRef}
                  patientName={patientData?.full_name}
                  patientMRN={patientData?.mrn}
                  studyDescription={studyInfo?.study.study_description}
                  studyModality={studyInfo?.study.modality}
                />
              </ErrorBoundary>
            ) : (
              <ErrorBoundary name="ImageViewer3D">
                <ImageViewer3D
                  patientName={patientData?.full_name}
                  patientMRN={patientData?.mrn}
                  studyDescription={studyInfo?.study.study_description}
                />
              </ErrorBoundary>
            )}
          </div>
        </motion.div>

        {/* Control Panel - Right Sidebar */}
        <motion.div
          initial={{ x: 300, opacity: 0 }}
          animate={{ x: 0, opacity: 1 }}
          transition={{ duration: 0.5, delay: 0.1 }}
          className="w-80 flex-shrink-0 flex flex-col border-l border-gray-700 overflow-hidden"
          style={{ background: '#0E1014' }}
        >
          {/* MS Report section — collapsible, at the top of right sidebar */}
          <div className="border-b border-gray-700">
            <button
              onClick={() => setReportPanelOpen(!reportPanelOpen)}
              className="w-full flex items-center justify-between hover:bg-gray-800 transition-colors"
              style={{ padding: '8px 12px' }}
            >
              <div className="flex items-center" style={{ gap: 6 }}>
                <FileText style={{ width: 16, height: 16, color: '#FBBF24' }} />
                <span style={{ fontSize: 13, fontWeight: 600, color: '#E7EBF2' }}>{t('report.title', 'MS Report')}</span>
              </div>
              <ChevronDown style={{ width: 14, height: 14, color: '#767E8E', transition: 'transform 0.15s', transform: reportPanelOpen ? 'rotate(180deg)' : 'none' }} />
            </button>
            {reportPanelOpen && (
              <div style={{ padding: '0 12px 12px' }}>
                <AIReportPanel onReportGenerated={(report) => { setReportToView(report); setReportPanelOpen(false); }} />
              </div>
            )}
          </div>

          {/* Main control panel */}
          <div className="flex-1 overflow-hidden">
            <ControlPanel />
          </div>
        </motion.div>
      </div>

      {/* Toast Notifications */}
      <Toaster
        position="top-right"
        theme={theme === 'dark' ? 'dark' : 'light'}
        richColors
        closeButton
        expand={false}
      />

      {/* Report Viewer Modal */}
      {reportToView && (
        <ReportViewerModal
          report={reportToView}
          isOpen={!!reportToView}
          onClose={() => setReportToView(null)}
          patientName={patientData?.full_name}
          patientMRN={patientData?.mrn}
          patientAge={patientData?.age}
          patientSex={patientData?.gender === 'male' ? 'M' : patientData?.gender === 'female' ? 'F' : undefined}
          studyDate={studyInfo?.study.study_date}
          studyDescription={studyInfo?.study.study_description}
          institutionName={studyInfo?.study.institution_name}
        />
      )}
    </div>
  );
}

export default ViewerApp;
