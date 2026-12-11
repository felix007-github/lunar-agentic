export type UserRole = "admin" | "member";
export type DocumentPermission = "read" | "edit";

export type AuthUser = Readonly<{
  id: string;
  username: string;
  displayName: string;
  role: UserRole;
  documentPermission?: DocumentPermission;
  active: boolean;
  createdAt: string;
}>;

export function canEditDocuments(user: Pick<AuthUser, "role" | "documentPermission"> | null | undefined) {
  return user?.role === "admin" || user?.documentPermission === "edit";
}

export type AccountCredentials = Readonly<{
  username: string;
  password: string;
  displayName?: string;
}>;

export type RegistrationStatus = Readonly<{
  setupRequired: boolean;
  registrationEnabled: boolean;
}>;
