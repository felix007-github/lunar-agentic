import dayjs, { type ConfigType } from "dayjs";
import { resolveCoreApiUrl } from "./core-api";

export const baseURL = resolveCoreApiUrl(import.meta.env.VITE_CORE_API_URL, import.meta.env.VITE_API_URL);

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
