export type UserRole = "admin" | "member";

export type AuthUser = Readonly<{
  id: string;
  username: string;
  displayName: string;
  role: UserRole;
  active: boolean;
  createdAt: string;
}>;

export type AccountCredentials = Readonly<{
  username: string;
  password: string;
  displayName?: string;
}>;

export type RegistrationStatus = Readonly<{
  setupRequired: boolean;
  registrationEnabled: boolean;
}>;
