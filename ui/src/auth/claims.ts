export interface AppUser {
  sub: string;
  tenant: string;
  name: string;
  groups: string[];
  roles: string[];
}

function asString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

export function toStringArray(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.filter((item): item is string => typeof item === "string");
  }
  if (typeof value === "string" && value.length > 0) {
    return [value];
  }
  return [];
}

export function toAppUser(profile: Record<string, unknown>): AppUser {
  const sub = asString(profile.sub) ?? "unknown";
  return {
    sub,
    tenant: asString(profile.tenant) ?? "",
    name: asString(profile.name) ?? asString(profile.preferred_username) ?? sub,
    groups: toStringArray(profile.groups).filter((group) => group.startsWith("/")),
    roles: toStringArray(profile.roles),
  };
}

export function isRecordsAdmin(user: AppUser | null): boolean {
  return user?.roles.includes("records-admin") ?? false;
}
