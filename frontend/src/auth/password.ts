export const MIN_PASSWORD_LENGTH = 6;
const MAX_PASSWORD_LENGTH = 128;
export const PASSWORD_LENGTH_ERROR = "密码需为 6–128 个字符。";

// Input attributes count UTF-16 units; validate the actual character count below.
export const PASSWORD_INPUT_LIMIT = MAX_PASSWORD_LENGTH * 2;

export function isValidPasswordLength(password: string) {
  const length = Array.from(password).length;
  return length >= MIN_PASSWORD_LENGTH && length <= MAX_PASSWORD_LENGTH;
}
