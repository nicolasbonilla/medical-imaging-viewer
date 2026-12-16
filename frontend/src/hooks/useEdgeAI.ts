/**
 * useEdgeAI — Hook for browser-based brain MRI screening with ONNX Runtime Web.
 *
 * Manages the Web Worker lifecycle, model loading, and classification.
 * The model runs entirely in the browser — no data leaves the device.
 *
 * Usage:
 *   const { classify, isModelLoaded, isClassifying, result, error } = useEdgeAI();
 *   // classify takes a grayscale pixel array + dimensions
 *   await classify(pixelData, width, height);
 *
 * @module hooks/useEdgeAI
 */

import { useCallback, useEffect, useRef, useState } from 'react';

const MODEL_URL = '/models/brain_screening.onnx';

/**
 * PRB-009: whether the model file is served, looked up ONCE per page and shared by every
 * viewer opening (it was requested at each opening). Resolves false — silently — when the
 * request fails or returns no model; an absent model is a switched-off feature, not an error.
 * Firebase Hosting's SPA rewrite answers 200 + index.html for ANY path, so a text/html answer
 * also means "absent" (ONNX must never parse HTML).
 */
let modelAvailability: Promise<boolean> | null = null;
function modelIsServed(): Promise<boolean> {
  if (!modelAvailability) {
    modelAvailability = fetch(MODEL_URL, { method: 'HEAD' })
      .then((res) => {
        const ct = res.headers.get('content-type') || '';
        return res.ok && !ct.includes('text/html');
      })
      .catch(() => false);
  }
  return modelAvailability;
}

export interface ScreeningResult {
  normal: number;
  abnormal: number;
  inferenceTimeMs: number;
  label: 'normal' | 'abnormal';
  confidence: number;
}

interface UseEdgeAIReturn {
  /** Classify a grayscale image slice. */
  classify: (pixelData: Float32Array, width: number, height: number) => void;
  /** Load the ONNX model (called lazily on first classify if not loaded). */
  loadModel: () => void;
  /** Whether the ONNX model is loaded and ready. */
  isModelLoaded: boolean;
  /** Whether the model is currently loading. */
  isModelLoading: boolean;
  /** Whether classification is in progress. */
  isClassifying: boolean;
  /** Latest screening result. */
  result: ScreeningResult | null;
  /** Error message if something went wrong. */
  error: string | null;
  /** Whether the model file exists and is available. */
  isModelAvailable: boolean | null;
  /** Reset result and error. */
  reset: () => void;
}

export function useEdgeAI(): UseEdgeAIReturn {
  const workerRef = useRef<Worker | null>(null);
  const [isModelLoaded, setIsModelLoaded] = useState(false);
  const [isModelLoading, setIsModelLoading] = useState(false);
  const [isClassifying, setIsClassifying] = useState(false);
  const [result, setResult] = useState<ScreeningResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isModelAvailable, setIsModelAvailable] = useState<boolean | null>(null);

  // Track pending classify request while model loads
  const pendingClassifyRef = useRef<{ pixelData: Float32Array; width: number; height: number; requestId: number } | null>(null);
  // RC-162 (PRB-037 item 16): every request to the worker takes a new id; only the answer to the latest classify
  // (and to the latest load) is used — an answer for an earlier slice is discarded.
  const requestSeqRef = useRef(0);
  const latestClassifyRef = useRef<number | null>(null);
  const latestLoadRef = useRef<number | null>(null);

  // Model availability: one shared lookup per page (PRB-009).
  useEffect(() => {
    let live = true;
    modelIsServed().then((served) => { if (live) setIsModelAvailable(served); });
    return () => { live = false; };
  }, []);

  // Create worker
  const getWorker = useCallback(() => {
    if (!workerRef.current) {
      workerRef.current = new Worker(
        new URL('../workers/edgeAI.worker.ts', import.meta.url),
        { type: 'module' },
      );

      workerRef.current.onmessage = (event) => {
        const msg = event.data;
        // RC-162: an answer that is not for the latest load or classify request is discarded
        const forLatestLoad = msg.requestId != null && msg.requestId === latestLoadRef.current;
        const forLatestClassify = msg.requestId != null && msg.requestId === latestClassifyRef.current;
        if (!forLatestLoad && !forLatestClassify) return;
        switch (msg.type) {
          case 'loaded':
            if (!forLatestLoad) return;
            setIsModelLoaded(true);
            setIsModelLoading(false);
            // If there's a pending classify, fire it now
            if (pendingClassifyRef.current) {
              const { pixelData, width, height, requestId } = pendingClassifyRef.current;
              pendingClassifyRef.current = null;
              workerRef.current?.postMessage(
                { type: 'classify', requestId, imageData: pixelData, width, height },
                [pixelData.buffer],
              );
            }
            break;
          case 'result': {
            if (!forLatestClassify) return;
            const { normal, abnormal, inferenceTimeMs } = msg.payload;
            const label = abnormal > normal ? 'abnormal' : 'normal';
            const confidence = Math.max(normal, abnormal);
            setResult({ normal, abnormal, inferenceTimeMs, label, confidence });
            setIsClassifying(false);
            break;
          }
          case 'error':
            setError(msg.payload);
            setIsModelLoading(false);
            setIsClassifying(false);
            break;
          case 'progress':
            // Could show progress, for now just a status update
            break;
        }
      };
    }
    return workerRef.current;
  }, []);

  // Cleanup worker on unmount
  useEffect(() => {
    return () => {
      workerRef.current?.terminate();
      workerRef.current = null;
    };
  }, []);

  const loadModel = useCallback(() => {
    if (isModelLoaded || isModelLoading) return;
    setIsModelLoading(true);
    setError(null);
    const worker = getWorker();
    const requestId = ++requestSeqRef.current;
    latestLoadRef.current = requestId;
    worker.postMessage({ type: 'load', requestId, modelUrl: MODEL_URL, useGPU: true });
  }, [isModelLoaded, isModelLoading, getWorker]);

  const classify = useCallback(
    (pixelData: Float32Array, width: number, height: number) => {
      setError(null);
      setIsClassifying(true);
      setResult(null);

      const worker = getWorker();
      const requestId = ++requestSeqRef.current;   // RC-162
      latestClassifyRef.current = requestId;

      if (!isModelLoaded) {
        // Store request and load model first
        pendingClassifyRef.current = { pixelData, width, height, requestId };
        if (!isModelLoading) {
          setIsModelLoading(true);
          const loadId = ++requestSeqRef.current;
          latestLoadRef.current = loadId;
          worker.postMessage({ type: 'load', requestId: loadId, modelUrl: MODEL_URL, useGPU: true });
        }
        return;
      }

      // Model is loaded — classify immediately, transferring the buffer
      worker.postMessage(
        { type: 'classify', requestId, imageData: pixelData, width, height },
        [pixelData.buffer],
      );
    },
    [isModelLoaded, isModelLoading, getWorker],
  );

  const reset = useCallback(() => {
    setResult(null);
    setError(null);
  }, []);

  return {
    classify,
    loadModel,
    isModelLoaded,
    isModelLoading,
    isClassifying,
    result,
    error,
    isModelAvailable,
    reset,
  };
}
