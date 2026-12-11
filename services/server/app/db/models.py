import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    name = Column(String, nullable=False)
    token_version = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    memberships = relationship("FamilyMember", back_populates="user", cascade="all, delete-orphan")


class Family(Base):
    __tablename__ = "families"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)
    location_history_retention_days = Column(Integer, nullable=True, default=None)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    members = relationship("FamilyMember", back_populates="family", cascade="all, delete-orphan")
    devices = relationship("Device", back_populates="family", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="family", cascade="all, delete-orphan")
    policy_profiles = relationship("PolicyProfile", back_populates="family", cascade="all, delete-orphan")
    places = relationship("FamilyPlace", back_populates="family", cascade="all, delete-orphan")


class FamilyMember(Base):
    __tablename__ = "family_members"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    family_id = Column(String, ForeignKey("families.id"), nullable=False)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    role = Column(String, nullable=False, default="parent")  # parent, child
    location_sharing_mode = Column(String, nullable=False, default="off", server_default="off")
    joined_at = Column(DateTime, default=utc_now, nullable=False)

    family = relationship("Family", back_populates="members")
    user = relationship("User", back_populates="memberships")

    @property
    def name(self) -> str:
        return self.user.name if self.user else ""

    @property
    def email(self) -> str:
        return self.user.email if self.user else ""


class Device(Base):
    __tablename__ = "devices"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    family_id = Column(String, ForeignKey("families.id"), nullable=False)
    child_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    name = Column(String, nullable=False)
    platform = Column(String, nullable=False, default="android")
    app_version = Column(String, nullable=True)
    pairing_code = Column(String, unique=True, index=True, nullable=True)
    pairing_code_expires_at = Column(DateTime, nullable=True)
    access_token_hash = Column(String, index=True, nullable=True)
    public_key = Column(String, nullable=True)
    refresh_token_hash = Column(String, index=True, nullable=True)
    refresh_token_expires_at = Column(DateTime, nullable=True)
    previous_access_token_hash = Column(String, nullable=True)
    previous_refresh_token_hash = Column(String, nullable=True)
    grace_expires_at = Column(DateTime, nullable=True)
    token_version = Column(Integer, default=1, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    last_check_in = Column(DateTime, nullable=True)
    protection_status = Column(JSON, nullable=True, default=None)
    geofence_state = Column(JSON, nullable=True, default=dict)
    policy_profile_id = Column(String, ForeignKey("policy_profiles.id", ondelete="SET NULL"), nullable=True)

    family = relationship("Family", back_populates="devices")
    policy_profile = relationship("PolicyProfile", back_populates="devices")
    policy = relationship("Policy", back_populates="device", uselist=False, cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="device", cascade="all, delete-orphan")
    locations = relationship("Location", back_populates="device", cascade="all, delete-orphan")
    app_usage = relationship("AppUsage", back_populates="device", cascade="all, delete-orphan")


class Policy(Base):
    __tablename__ = "policies"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String, ForeignKey("devices.id"), unique=True, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    rules = Column(JSON, default=list, nullable=False)
    app_rules = Column(JSON, default=list, nullable=False)
    web_rules = Column(JSON, default=list, nullable=False)
    time_rules = Column(JSON, default=list, nullable=False)
    location_rules = Column(JSON, default=list, nullable=False)
    ml_settings = Column(JSON, default=dict, nullable=False)
    web_filtering = Column(JSON, nullable=True, default=dict)
    screen_time = Column(JSON, nullable=True, default=dict)
    location_settings = Column(JSON, nullable=True, default=dict)
    override_shared_web_filtering = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    device = relationship("Device", back_populates="policy")


class PolicyProfile(Base):
    """Reusable family Web Safety & shared web-rules profile assignable to multiple devices."""

    __tablename__ = "policy_profiles"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    family_id = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    web_filtering = Column(JSON, nullable=False, default=dict)
    web_rules = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    family = relationship("Family", back_populates="policy_profiles")
    devices = relationship("Device", back_populates="policy_profile")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String, ForeignKey("devices.id"), nullable=False)
    family_id = Column(String, ForeignKey("families.id"), nullable=False)
    category = Column(String, nullable=False)
    severity = Column(String, nullable=False, default="medium")
    summary = Column(String, nullable=False)
    app_name = Column(String, nullable=True)
    context = Column(String, nullable=True)
    details = Column(String, nullable=True)
    confidence = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    acknowledged_at = Column(DateTime, nullable=True)

    device = relationship("Device", back_populates="alerts")
    family = relationship("Family", back_populates="alerts")


class Location(Base):
    __tablename__ = "locations"
    __table_args__ = (Index("ix_locations_device_timestamp", "device_id", "timestamp"),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String, ForeignKey("devices.id"), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    source = Column(String, nullable=True)
    precision = Column(String, nullable=True)
    accuracy_meters = Column(Float, nullable=True)
    place_name = Column(String, nullable=True)
    note = Column(String, nullable=True)
    timestamp = Column(DateTime, default=utc_now, nullable=False)

    device = relationship("Device", back_populates="locations")


class AppUsage(Base):
    __tablename__ = "app_usage"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String, ForeignKey("devices.id"), nullable=False)
    process_name = Column(String, nullable=False)
    display_name = Column(String, nullable=True)
    window_title = Column(String, nullable=True)
    started_at = Column(DateTime, nullable=False)
    duration_seconds = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    device = relationship("Device", back_populates="app_usage")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key = Column(String, primary_key=True)
    value = Column(String, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint = Column(String, unique=True, index=True, nullable=False)
    p256dh = Column(String, nullable=False)
    auth = Column(String, nullable=False)
    min_severity = Column(String, nullable=False, default="low")
    user_agent = Column(String, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class TimeRequest(Base):
    __tablename__ = "time_requests"
    __table_args__ = (Index("ix_time_requests_family_status", "family_id", "status", "created_at"),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String, ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True)
    family_id = Column(String, ForeignKey("families.id", ondelete="CASCADE"), nullable=False, index=True)
    scope = Column(String, nullable=False, default="device")
    target = Column(String, nullable=True)
    requested_minutes = Column(Integer, nullable=False, default=15)
    granted_minutes = Column(Integer, nullable=True)
    reason = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending")
    parent_note = Column(String, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by_user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    device = relationship("Device")
    family = relationship("Family")

    user = relationship("User")


class FamilyPlace(Base):
    """Family-level Saved Place (geofence) assignable to all mobile devices or specific devices."""

    __tablename__ = "family_places"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    family_id = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    radius_meters = Column(Float, nullable=False, default=150.0)
    notify_on_enter = Column(Boolean, nullable=False, default=True)
    notify_on_exit = Column(Boolean, nullable=False, default=True)
    apply_to_all_mobile = Column(Boolean, nullable=False, default=True)
    device_ids = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    family = relationship("Family", back_populates="places")
