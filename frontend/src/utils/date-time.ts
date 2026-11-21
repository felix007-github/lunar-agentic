import dayjs, { type ConfigType } from "dayjs";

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
