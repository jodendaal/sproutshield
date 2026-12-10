import uuid

from sqlalchemy.orm import Session

from app.core.security import get_password_hash, verify_password
from app.db.models import Device, Family, FamilyMember, User


def get_user(db: Session, user_id: str) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email).first()


def create_user(db: Session, email: str, password: str, name: str) -> User:
    user = User(
        email=email,
        hashed_password=get_password_hash(password),
        name=name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    user = get_user_by_email(db, email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def bump_user_token_version(db: Session, user: User) -> User:
    user.token_version = (user.token_version or 1) + 1
    db.commit()
    db.refresh(user)
    return user


def update_user_password(db: Session, user: User, new_password: str) -> User:
    user.hashed_password = get_password_hash(new_password)
    user.token_version = (user.token_version or 1) + 1
    db.commit()
    db.refresh(user)
    return user


def create_family(db: Session, name: str, owner_user_id: str) -> Family:
    family = Family(name=name)
    db.add(family)
    db.flush()
    member = FamilyMember(family_id=family.id, user_id=owner_user_id, role="parent")
    db.add(member)
    db.commit()
    db.refresh(family)
    return family


def get_family(db: Session, family_id: str) -> Family | None:
    return db.query(Family).filter(Family.id == family_id).first()


def list_user_families(db: Session, user_id: str) -> list[Family]:
    return (
        db.query(Family)
        .join(FamilyMember)
        .filter(FamilyMember.user_id == user_id)
        .all()
    )


def update_family(db: Session, family: Family, name: str) -> Family:
    family.name = name
    db.commit()
    db.refresh(family)
    return family


def add_family_member(db: Session, family: Family, user: User, role: str) -> FamilyMember:
    member = FamilyMember(family_id=family.id, user_id=user.id, role=role)
    db.add(member)
    db.commit()
    db.refresh(member)
    return member


def create_child_user(db: Session, name: str) -> User:
    user = User(
        email=f"child+{uuid.uuid4().hex[:12]}@sproutshield.local",
        hashed_password=get_password_hash(uuid.uuid4().hex),
        name=name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def update_device_child(db: Session, device: Device, child_user_id: str | None) -> Device:
    device.child_user_id = child_user_id
    db.commit()
    db.refresh(device)
    return device
