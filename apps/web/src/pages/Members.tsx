import {useState, type FormEvent} from "react";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {Copy, Link2, UserMinus, UserPlus, X} from "lucide-react";
import {ApiError} from "../api/client";
import {errorText, keys, useAction, useApi} from "../api/react";
import {useMembers, usePeople, type Member, type Schemas} from "../api/queries";
import {formatDate, useI18n, type MessageKey} from "../i18n";
import {Badge, Button, ConfirmButton, EmptyState, Input, LoadError, Select, Skeleton, useToast} from "../ui";
import {RoleLabel} from "./RoleLabel";

type Role = "owner" | "admin" | "member" | "viewer";
const ROLES: Role[] = ["owner", "admin", "member", "viewer"];
type Invitation = Schemas["InvitationOut"];
type Created = Schemas["CreatedInvitation"];

/** The link a person opens to accept; the token sits after "#", so it never reaches a server log. */
export const invitationLink = (token: string) => `${location.origin}/invite#${token}`;

/**
 * PB-1402: members with their roles, and for owners and admins: change roles, remove members, invite by link,
 * add by OIDC subject. The rules match the server's (member_routes.py), so no control offers what it refuses.
 */
export function Members({wid, myRole}: {wid: string; myRole: string}) {
  const {t} = useI18n();
  const api = useApi();
  const members = useMembers(wid);
  const person = usePeople(wid);
  const me = useQuery({
    queryKey: ["me"],
    queryFn: ({signal}) => api.get<Schemas["Me"]>("/me", signal),
    staleTime: Infinity,
  });
  const shellManager = myRole === "owner" || myRole === "admin";
  const self =
    members.isSuccess && me.isSuccess
      ? members.data.find(m => m.subject === me.data.subject && m.kind !== "agent")
      : undefined;
  // The shell can be older than the roster. Never grant more than both sources confirm.
  const effectiveRole =
    shellManager && self?.role === "owner" && myRole === "owner"
      ? "owner"
      : shellManager && (self?.role === "owner" || self?.role === "admin")
        ? "admin"
        : "";
  const manage = !!effectiveRole;
  const denied = [members.error, me.error].some(
    error => error instanceof ApiError && [401, 403, 404].includes(error.status),
  );
  const visible = denied ? [] : (members.data ?? []);
  const owners = visible.filter(m => m.role === "owner").length;
  const managementUnconfirmed = shellManager && (!members.isSuccess || !me.isSuccess || !self);
  return (
    <>
      <LoadError error={errorText(members.error)} busy={members.isFetching} onRetry={() => void members.refetch()} />
      <LoadError error={errorText(me.error)} busy={me.isFetching} onRetry={() => void me.refetch()} />
      {members.isPending && <Skeleton lines={2} />}
      {members.isError && visible.length > 0 && (
        <p className="meta" role="status">
          {t("members.lastKnownRoster")}
        </p>
      )}
      {visible.length > 0 && (
        <ul className="list member-list">
          {visible.map(m => (
            <MemberRow
              key={`${wid}:${m.subject}`}
              wid={wid}
              member={m}
              name={person(m.subject)}
              self={me.isSuccess && m.subject === me.data.subject}
              myRole={effectiveRole}
              manage={manage}
              lastOwner={m.role === "owner" && owners <= 1}
            />
          ))}
        </ul>
      )}
      {!manage && (
        <p className="meta" role="status">
          {t(managementUnconfirmed ? "members.managementUnconfirmed" : "settings.membersReadOnly")}
        </p>
      )}
      <details className="role-help">
        <summary>{t("members.rolesTitle")}</summary>
        <dl>
          {ROLES.map(r => (
            <div key={r}>
              <dt>{t(`role.${r}` as MessageKey)}</dt>
              <dd>{t(`members.roleHelp.${r}` as MessageKey)}</dd>
            </div>
          ))}
        </dl>
      </details>
      {manage && <Invitations key={`invitations:${wid}:${effectiveRole}`} wid={wid} myRole={effectiveRole} />}
      {manage && <AddBySubject key={`add:${wid}:${effectiveRole}`} wid={wid} myRole={effectiveRole} />}
    </>
  );
}

function grantable(myRole: string) {
  return ROLES.filter(r => r !== "owner" || myRole === "owner");
}

function MemberRow({
  wid,
  member: m,
  name,
  self,
  myRole,
  manage,
  lastOwner,
}: {
  wid: string;
  member: Member;
  name: string;
  self: boolean;
  myRole: string;
  manage: boolean;
  lastOwner: boolean;
}) {
  const {t} = useI18n();
  const api = useApi();
  const toast = useToast();
  const qc = useQueryClient();
  const [saving, setSaving] = useState(false);
  const remove = useAction();
  const path = `/workspaces/${wid}/members/${encodeURIComponent(m.subject)}`;
  // Same rules as the server: only owners touch owners, and the last owner stays.
  const locked = lastOwner
    ? t("members.lastOwner")
    : m.role === "owner" && myRole !== "owner"
      ? t("members.ownerOnly")
      : "";
  const label = (
    <span className="grow">
      {name}
      {self && <span className="meta"> · {t("members.you")}</span>}
      {m.kind === "agent" && <span className="meta"> · {t("settings.agentMember")}</span>}
    </span>
  );
  if (!manage || self || locked) {
    return (
      <li>
        {label}
        <RoleLabel role={m.role} />
        {manage && locked && !self && <span className="sr-only">{locked}</span>}
      </li>
    );
  }
  return (
    <li>
      {label}
      <span className="row-end">
        <Select
          label={t("members.changeRole", {name})}
          hideLabel
          value={m.role}
          disabled={saving}
          onChange={async e => {
            const role = e.target.value;
            setSaving(true);
            try {
              await api.put(path, {role});
              toast(t("members.roleChanged", {name, role: t(`role.${role}` as MessageKey)}), "success");
            } catch (err) {
              toast(errorText(err), "critical");
            } finally {
              await qc.invalidateQueries({queryKey: keys.workspace(wid, "members")});
              setSaving(false);
            }
          }}
        >
          {grantable(myRole).map(r => (
            <option key={r} value={r}>
              {t(`role.${r}` as MessageKey)}
            </option>
          ))}
        </Select>
        <ConfirmButton
          variant="ghost"
          icon={UserMinus}
          aria-label={t("members.remove", {name})}
          title={t("members.removeTitle", {name})}
          message={t("members.removeMessage", {name})}
          confirmLabel={t("common.remove")}
          busy={remove.busy}
          error={errorText(remove.error)}
          onConfirm={async () => {
            const ok = await remove.run(() => api.del(path), keys.workspace(wid, "members"));
            if (ok) toast(t("members.removed", {name}), "success");
            return ok;
          }}
        />
      </span>
    </li>
  );
}

function Invitations({wid, myRole}: {wid: string; myRole: string}) {
  const {t, lang} = useI18n();
  const api = useApi();
  const toast = useToast();
  const action = useAction();
  const revoke = useAction();
  const [role, setRole] = useState<Role>("member");
  const [label, setLabel] = useState("");
  const [created, setCreated] = useState<Created | null>(null);
  const listKey = keys.workspace(wid, "invitations");
  const list = useQuery({
    queryKey: listKey,
    queryFn: ({signal}) => api.get<Invitation[]>(`/workspaces/${wid}/invitations`, signal),
  });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    let made: Created | null = null;
    const ok = await action.run(async () => {
      made = await api.post<Created>(`/workspaces/${wid}/invitations`, {role, label});
    }, listKey);
    if (ok && made) {
      setCreated(made);
      setLabel("");
    }
  };
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast(t("members.copied"), "success");
    } catch {
      toast(t("members.copyFailed"), "warning");
    }
  };
  const open = list.data ?? [];
  return (
    <section className="subsection" aria-labelledby="invite-title">
      <h3 id="invite-title">{t("members.inviteTitle")}</h3>
      <p className="meta">
        {t("members.inviteHint")} {t("members.inviteForHint")}
      </p>
      <form className="form-row" onSubmit={submit}>
        <Select label={t("members.role")} value={role} onChange={e => setRole(e.target.value as Role)}>
          {grantable(myRole).map(r => (
            <option key={r} value={r}>
              {t(`role.${r}` as MessageKey)}
            </option>
          ))}
        </Select>
        <Input label={t("members.inviteFor")} value={label} maxLength={200} onChange={e => setLabel(e.target.value)} />
        <Button type="submit" variant="primary" icon={Link2} busy={action.busy}>
          {t("members.createInvite")}
        </Button>
      </form>
      {action.error && <p role="alert">{errorText(action.error)}</p>}
      {created && (
        <div className="invite-created" role="status">
          <strong>
            {created.label ? t("members.inviteCreated", {label: created.label}) : t("members.inviteCreatedAnyone")}
          </strong>
          <div className="form-row">
            <Input
              label={t("members.inviteLink")}
              hideLabel
              readOnly
              value={invitationLink(created.token)}
              onFocus={e => e.currentTarget.select()}
            />
            <Button icon={Copy} onClick={() => copy(invitationLink(created.token))}>
              {t("members.copy")}
            </Button>
            <Button variant="ghost" icon={X} aria-label={t("common.close")} onClick={() => setCreated(null)} />
          </div>
          <p className="meta">{t("members.inviteOnce", {date: formatDate(created.expires_at, lang)})}</p>
        </div>
      )}
      {open.length > 0 && (
        <>
          <h4>{t("members.pending")}</h4>
          <ul className="list">
            {open.map(i => {
              const name = i.label || t("members.noLabel");
              return (
                <li key={i.id}>
                  <span className="grow">{name}</span>
                  <span className="row-end">
                    <RoleLabel role={i.role} />
                    {i.expired ? (
                      <Badge tone="warning">{t("members.expired")}</Badge>
                    ) : (
                      <span className="meta">{t("members.expires", {date: formatDate(i.expires_at, lang)})}</span>
                    )}
                    <Button
                      variant="ghost"
                      icon={X}
                      busy={revoke.busy}
                      aria-label={t("members.revoke", {label: name})}
                      onClick={async () => {
                        if (await revoke.run(() => api.del(`/workspaces/${wid}/invitations/${i.id}`), listKey))
                          toast(t("members.revoked"), "success");
                      }}
                    />
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {list.error && <EmptyState title={t("members.pending")}>{errorText(list.error)}</EmptyState>}
    </section>
  );
}

function AddBySubject({wid, myRole}: {wid: string; myRole: string}) {
  const {t} = useI18n();
  const api = useApi();
  const toast = useToast();
  const action = useAction();
  const [subject, setSubject] = useState("");
  const [role, setRole] = useState<Role>("member");
  return (
    <details className="subsection">
      <summary>{t("members.bySubject")}</summary>
      <p className="meta">{t("members.bySubjectHint")}</p>
      <form
        className="form-row"
        onSubmit={async e => {
          e.preventDefault();
          const ok = await action.run(
            () => api.post(`/workspaces/${wid}/members`, {subject: subject.trim(), role}),
            keys.workspace(wid, "members"),
          );
          if (ok) {
            setSubject("");
            toast(t("members.added"), "success");
          }
        }}
      >
        <Input
          label={t("members.subject")}
          value={subject}
          required
          maxLength={255}
          autoComplete="off"
          spellCheck={false}
          onChange={e => setSubject(e.target.value)}
        />
        <Select label={t("members.role")} value={role} onChange={e => setRole(e.target.value as Role)}>
          {grantable(myRole).map(r => (
            <option key={r} value={r}>
              {t(`role.${r}` as MessageKey)}
            </option>
          ))}
        </Select>
        <Button type="submit" icon={UserPlus} busy={action.busy} disabled={!subject.trim()}>
          {t("members.add")}
        </Button>
      </form>
      {action.error && <p role="alert">{errorText(action.error)}</p>}
    </details>
  );
}
