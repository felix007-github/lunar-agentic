import * as pdfjsLib from "pdfjs-dist";
import type { PDFDocumentProxy } from "pdfjs-dist";
import PdfWorker from "pdfjs-dist/build/pdf.worker.min.mjs?worker&inline";

pdfjsLib.GlobalWorkerOptions.workerPort = new PdfWorker();

const pdfDocumentPromises = new Map<string, Promise<PDFDocumentProxy>>();

const pdfjsAssetBaseUrl = new URL(`${import.meta.env.BASE_URL}pdfjs/`, window.location.origin).toString();
const cMapUrl = `${pdfjsAssetBaseUrl}cmaps/`;
const iccUrl = `${pdfjsAssetBaseUrl}iccs/`;
const standardFontDataUrl = `${pdfjsAssetBaseUrl}standard_fonts/`;
const wasmUrl = `${pdfjsAssetBaseUrl}wasm/`;

export function loadReviewPdf(pdfUrl: string) {
  if (!pdfDocumentPromises.has(pdfUrl)) {
    pdfDocumentPromises.set(
      pdfUrl,
      pdfjsLib.getDocument({
        url: pdfUrl,
        cMapUrl,
        iccUrl,
        standardFontDataUrl,
        wasmUrl,
        useSystemFonts: true,
        isOffscreenCanvasSupported: false,
      }).promise,
    );
  }

  return pdfDocumentPromises.get(pdfUrl)!;
}

export async function getReviewPdfPageCount(pdfUrl: string) {
  const pdf = await loadReviewPdf(pdfUrl);
  return pdf.numPages;
}

export async function renderReviewPdfPage(
  pdfUrl: string,
  pageNumber: number,
  canvas: HTMLCanvasElement,
  scale = 2.25,
) {
  const pdf = await loadReviewPdf(pdfUrl);
  const page = await pdf.getPage(pageNumber);
  const viewport = page.getViewport({ scale });
  const outputScale = window.devicePixelRatio || 1;
  const context = canvas.getContext("2d");

  if (!context) {
    throw new Error("Canvas 2D context is not available.");
  }

  canvas.width = Math.floor(viewport.width * outputScale);
  canvas.height = Math.floor(viewport.height * outputScale);

  await page.render({
    canvas,
    canvasContext: context,
    viewport,
    transform: outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : undefined,
  }).promise;

  if (isCanvasBlank(canvas)) {
    throw new Error("PDF page rendered blank.");
  }

  return {
    width: viewport.width,
    height: viewport.height,
  };
}

function isCanvasBlank(canvas: HTMLCanvasElement) {
  const sampleCanvas = document.createElement("canvas");
  const sampleSize = 96;
  sampleCanvas.width = sampleSize;
  sampleCanvas.height = sampleSize;

  const sampleContext = sampleCanvas.getContext("2d", { willReadFrequently: true });
  if (!sampleContext) {
    return false;
  }

  sampleContext.drawImage(canvas, 0, 0, sampleSize, sampleSize);
  const pixels = sampleContext.getImageData(0, 0, sampleSize, sampleSize).data;
  for (let offset = 0; offset < pixels.length; offset += 4) {
    const red = pixels[offset];
    const green = pixels[offset + 1];
    const blue = pixels[offset + 2];
    const alpha = pixels[offset + 3];

    if (alpha > 0 && (red < 245 || green < 245 || blue < 245)) {
      return false;
    }
  }

  return true;
}
