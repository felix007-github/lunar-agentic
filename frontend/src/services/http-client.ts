import axios from "axios";
import type {
  AxiosError,
  AxiosInstance,
  AxiosResponse,
  InternalAxiosRequestConfig,
  RawAxiosRequestConfig,
} from "axios";
import { baseURL } from "./documents-base";
import { currentSessionVersion, notifySessionExpired, sessionRequestSignal } from "./authenticated-fetch.mjs";

interface CustomRawAxiosRequestConfig extends RawAxiosRequestConfig {
  hiddenLoading?: boolean;
}
interface CustomInternalAxiosRequestConfig extends InternalAxiosRequestConfig {
  hiddenLoading?: boolean;
  sessionVersion?: number;
}

interface ResultObject<T> {
  code: number;
  success: boolean;
  message: string;
  data: T;
  status?: number;
}
class Request {
  instance: AxiosInstance;

  constructor() {

    this.instance = axios.create({
      baseURL,
      withCredentials: true,
      // timeout: 10000,
      headers: {
        "Content-Type": "application/json",
      },
    });

    this.instance.interceptors.request.use(
      this.requestBefore.bind(this),
      this.requestError.bind(this)
    );
    this.instance.interceptors.response.use(
      this.responseBefore.bind(this),
      this.responseError.bind(this)
    );
  }

  requestBefore(config: CustomInternalAxiosRequestConfig) {
    config.signal = sessionRequestSignal(config.signal);
    config.sessionVersion = currentSessionVersion();
    return config;
  }

  requestError(err: Error) {
    return Promise.resolve({
      success: false,
      message: err.message || "Request error",
    });
  }

  async responseBefore(res: AxiosResponse) {
    if ((res.config as CustomInternalAxiosRequestConfig).sessionVersion !== currentSessionVersion()) {
      throw new DOMException("账号状态已变化。", "AbortError");
    }
    if (res.data && typeof res.data === "object" && "code" in res.data) {
      res.data.success = res.data?.code === 0;
      return res.data;
    }

    return {
      code: 0,
      success: true,
      message: "",
      data: res.data,
    };
  }

  async responseError(err: AxiosError) {
    const requestVersion = (err.config as CustomInternalAxiosRequestConfig | undefined)?.sessionVersion;
    if (err.response?.status === 401 && requestVersion === currentSessionVersion()) notifySessionExpired();
    const res = err?.response?.data as (Partial<ResultObject<unknown>> & { error?: unknown; detail?: unknown }) | undefined;
    return Promise.resolve({
      success: false,
      message: res?.message
        || (typeof res?.error === "string" ? res.error : undefined)
        || (typeof res?.detail === "string" ? res.detail : undefined)
        || err.message || "Response error",
      ...(err.response && { status: err.response.status }),
    });
  }

  request<T = unknown>(
    config: CustomRawAxiosRequestConfig
  ): Promise<ResultObject<T>> {
    return this.instance.request(config);
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  get<T = any>(
    url: string,
    config?: CustomRawAxiosRequestConfig
  ): Promise<ResultObject<T>> {
    return this.instance.get(url, config);
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  post<T = any>(
    url: string,
    data?: unknown,
    config?: CustomRawAxiosRequestConfig
  ): Promise<ResultObject<T>> {
    return this.instance.post(url, data, config);
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  put<T = any>(
    url: string,
    data?: unknown,
    config?: CustomRawAxiosRequestConfig
  ): Promise<ResultObject<T>> {
    return this.instance.put(url, data, config);
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  delete<T = any>(
    url: string,
    config?: CustomRawAxiosRequestConfig
  ): Promise<ResultObject<T>> {
    return this.instance.delete(url, config);
  }
}

export default new Request();
