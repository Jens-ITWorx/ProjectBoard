import argparse
from sqlalchemy import select
from .database import session_factory
from .models import Workspace, Membership

def main():
    parser = argparse.ArgumentParser(description="Provision an initial workspace and owner from a verified OIDC subject")
    parser.add_argument("name")
    parser.add_argument("subject")
    args = parser.parse_args()
    if not args.name.strip() or not args.subject.strip():
        parser.error("Name and subject are required")
    with session_factory()() as db, db.begin():
        existing = db.scalar(select(Workspace).join(Membership).where(Workspace.name == args.name, Membership.subject == args.subject, Membership.role == "owner"))
        if existing:
            print(existing.id)
            return
        workspace = Workspace(name=args.name)
        db.add(workspace)
        db.flush()
        db.add(Membership(workspace_id=workspace.id, subject=args.subject, role="owner"))
        print(workspace.id)

if __name__ == "__main__":
    main()
