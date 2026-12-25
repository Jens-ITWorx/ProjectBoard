import {useI18n} from "../i18n";
import {Badge} from "../ui";

const roles = ["owner", "admin", "member", "viewer"];

/** Kept out of Settings so that the start page does not pull the lazy settings route into the startup bundle (M13). */
export function RoleLabel({role}: {role: string}) {
  const {t} = useI18n();
  return (
    <Badge tone={role === "owner" || role === "admin" ? "info" : "neutral"}>
      {roles.includes(role) ? t(`role.${role}` as never) : role}
    </Badge>
  );
}
