import axios from "axios";
import type {
  AxiosError,
  AxiosInstance,
  AxiosResponse,
  InternalAxiosRequestConfig,
  RawAxiosRequestConfig,
} from "axios";
import { baseURL } from "./documents-base";

interface CustomRawAxiosRequestConfig extends RawAxiosRequestConfig {
  hiddenLoading?: boolean;
}
interface CustomInternalAxiosRequestConfig extends InternalAxiosRequestConfig {
  hiddenLoading?: boolean;
}

interface ResultObject<T> {
  code: number;
  success: boolean;
  message: string;
  data: T;
}
class Request {
  instance: AxiosInstance;

  constructor() {

    this.instance = axios.create({
      baseURL,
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
    return config;
  }

  requestError(err: Error) {
    return Promise.resolve({
      success: false,
      message: err.message || "Request error",
    });
  }

  async responseBefore(res: AxiosResponse) {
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
    const res = err?.response?.data as ResultObject<unknown>;
    return Promise.resolve({
      success: false,
      message: res?.message || err.message || "Response error",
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
