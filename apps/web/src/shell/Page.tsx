import {useEffect, type ReactNode} from "react";

export {EmptyState} from "../ui";

/** The single page title (h1) plus the browser tab title. `before` and `after` stand next to the title. */
export function Page({
  title,
  before,
  after,
  actions,
  children,
}: {
  title: string;
  before?: ReactNode;
  after?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = title + " · ProjectBoard";
  }, [title]);
  return (
    <section className="page">
      <div className="page-header">
        <div className="page-title">
          {before}
          <h1>{title}</h1>
          {after}
        </div>
        {actions && <div className="actions">{actions}</div>}
      </div>
      {children}
    </section>
  );
}
