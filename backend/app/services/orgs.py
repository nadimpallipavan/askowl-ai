"""Create businesses and users; load the demo business on first start."""

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.security import hash_password, no_password
from app.db.models import EvalCase, Organization, User
from app.services import documents

DEMO_EMAIL = "demo@askowl.ai"
DEMO_PASSWORD = "demo1234"


class EmailTakenError(ValueError):
    pass


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "business")[:60]


def unique_slug(db: Session, name: str) -> str:
    base, n = slugify(name), 1
    slug = base
    while db.scalar(select(Organization.id).where(Organization.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    return slug


def create_org_with_owner(
    db: Session,
    business_name: str,
    email: str,
    password: str | None,
    name: str = "",
    google_sub: str = "",
    source: str = "",
) -> User:
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise EmailTakenError("An account with this email already exists.")
    import re

    from app.services import plans

    org = Organization(name=business_name.strip(), slug=unique_slug(db, business_name))
    org.signup_source = re.sub(r"[^a-z0-9:._-]", "", (source or "").lower())[:80]  # e.g. "chat-bright-dental"
    plans.start_trial(org)  # every new business starts on the free trial
    db.add(org)
    db.flush()
    user = User(
        org_id=org.id,
        email=email,
        name=name.strip()[:200],
        password_hash=hash_password(password) if password else no_password(),
        google_sub=google_sub,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def seed_from_folder(db: Session, org: Organization, tenant: str) -> None:
    """Load a sample tenant folder (kb/*.md + eval/testset.json) into an org."""
    folder = config.TENANTS_DIR / tenant
    for path in sorted((folder / "kb").glob("*.md")):
        documents.add_document(db, org, path.name, path.read_bytes(), "text/markdown")
    tests = folder / "eval" / "testset.json"
    if tests.exists():
        for t in json.loads(tests.read_text()):
            db.add(
                EvalCase(
                    org_id=org.id,
                    question=t["question"],
                    expected_keywords=json.dumps(t.get("expected_keywords", [])),
                    should_handoff=bool(t.get("should_handoff")),
                )
            )
        db.commit()


def seed_demo(db: Session) -> None:
    if db.scalar(select(User.id).where(User.email == DEMO_EMAIL)):
        return
    user = create_org_with_owner(db, "StreamLine TV & Internet (demo)", DEMO_EMAIL, DEMO_PASSWORD, "Demo")
    org = db.get(Organization, user.org_id)
    seed_from_folder(db, org, "demo_streaming")
    print(f"[seed] demo business ready: login {DEMO_EMAIL} / {DEMO_PASSWORD}")
