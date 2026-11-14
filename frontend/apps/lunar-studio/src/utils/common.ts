import dayjs, { type ConfigType } from "dayjs";

const isDev = import.meta.env.MODE === "development";

export const baseURL = isDev ? "http://127.0.0.1:8000/api" : "http://10.123.4.202:8299/api";

export const formatTime = (value: ConfigType, format: string = 'YYYY-MM-DD HH:mm:ss'): string => {
  if (value === null || value === undefined) return '';
  let v = value;
  if (typeof v === 'number' && v > 0 && v < 1e12) {
    v = v * 1000;
  }
  const d = dayjs(v);
  if (!d.isValid()) return String(value);
  return d.format(format);
};


export const downloadHtmlFile = (html: string, filename: string) => {
  const blobUrl = URL.createObjectURL(
    new Blob([html], { type: "text/html;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}

export async function downloadPdfFile(url: string, filename: string) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Failed to download PDF: ${response.status}`);
  }

  const blob = await response.blob();
  const blobUrl = URL.createObjectURL(
    blob.type ? blob : new Blob([blob], { type: "application/pdf" }),
  );
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename.toLowerCase().endsWith(".pdf") ? filename : `${filename}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}

async function waitForElement(selector: string, timeout = 5000): Promise<void> {
  return new Promise((resolve) => {
    const startTime = Date.now();

    function checkElement() {
      const element = document.querySelector(selector);
      if (element) {
        resolve();
        return;
      }

      if (Date.now() - startTime > timeout) {
        console.warn(`Element ${selector} not found within ${timeout}ms`);
        resolve();
        return;
      }

      requestAnimationFrame(checkElement);
    }

    checkElement();
  });
}

// 等待DOM内容完全渲染的高级方法
export async function waitForDOMComplete(data: {
  waitDomClassName: string;
}): Promise<void> {
  const { waitDomClassName } = data;

  // 1. 等待微任务队列清空
  await new Promise((resolve) => setTimeout(resolve, 0));

  // 2. 等待关键DOM元素出现
  if (waitDomClassName) await waitForElement(waitDomClassName);

  // 3. 等待额外的渲染帧（确保内容填充完成）
  await new Promise((resolve) =>
    requestAnimationFrame(() => resolve(undefined))
  );

  // 4. 可选：使用MutationObserver监听DOM变化停止
  return new Promise((resolve) => {
    const observer = new MutationObserver(() => {
      // DOM变化后短暂延迟，然后停止观察
      clearTimeout(timer);
      timer = setTimeout(() => {
        observer.disconnect();
        resolve();
      }, 50);
    });

    let timer: ReturnType<typeof setTimeout>;
    const targetElement = document.querySelector(waitDomClassName);
    if (targetElement) {
      observer.observe(targetElement, {
        childList: true,
        subtree: true,
        attributes: true,
      });

      // 如果500ms内没有DOM变化，认为渲染完成
      timer = setTimeout(() => {
        observer.disconnect();
        resolve();
      }, 500);
    } else {
      resolve();
    }
  });
}
