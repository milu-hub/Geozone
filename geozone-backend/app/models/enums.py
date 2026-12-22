"""业务枚举字典：与《接口文档》附录 B / 详细设计 3.4 对齐（varchar + CHECK 约束）。"""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    ACTIVE = "active"
    BANNED = "banned"


class WorkspaceType(StrEnum):
    PERSONAL = "personal"
    TEAM = "team"


class WorkspaceRole(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class TargetType(StrEnum):
    OBJECT = "object"
    ROUTE = "route"
    REGION = "region"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class GeometryKind(StrEnum):
    POINT = "point"
    LINE = "line"
    POLYGON = "polygon"
    ANY = "any"


class FieldType(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    DATETIME = "datetime"
    ENUM_SINGLE = "enum_single"
    ENUM_MULTI = "enum_multi"
    BOOL = "bool"
    IMAGE = "image"
    FILE = "file"
    PHONE = "phone"
    RELATION = "relation"
    LONGTEXT = "longtext"


class Visibility(StrEnum):
    PRIVATE = "private"
    SHARED = "shared"
    PUBLIC = "public"


class ObjectStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class RoadDirection(StrEnum):
    TWO_WAY = "two_way"
    ONE_WAY_FORWARD = "one_way_forward"
    ONE_WAY_BACKWARD = "one_way_backward"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    FIELD_VERIFIED = "field_verified"
    PLATFORM_VERIFIED = "platform_verified"


class TravelMode(StrEnum):
    FOOT = "foot"
    VEHICLE = "vehicle"


class OpeningStatus(StrEnum):
    UNKNOWN = "unknown"
    OPEN = "open"
    RESTRICTED = "restricted"
    CLOSED = "closed"


class ConnectorType(StrEnum):
    STAIRS = "stairs"
    ELEVATOR = "elevator"
    ESCALATOR = "escalator"
    RAMP = "ramp"


class ConnectionType(StrEnum):
    WALKABLE = "walkable"
    PASSAGE = "passage"


class ResourceType(StrEnum):
    PROJECT = "project"
    REGION = "region"
    LAYER = "layer"
    OBJECT = "object"


class GranteeType(StrEnum):
    USER = "user"
    WORKSPACE = "workspace"
    PUBLIC = "public"


class PermissionLevel(StrEnum):
    VIEW = "view"
    EDIT = "edit"
    MANAGE = "manage"


class VersionSource(StrEnum):
    PUBLISH = "publish"
    ROLLBACK = "rollback"


class EditAction(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    RESTORE = "restore"
    PUBLISH = "publish"
    ROLLBACK = "rollback"


class ContributionType(StrEnum):
    ADD = "add"
    MODIFY = "modify"
    FIX = "fix"


class ContributionStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    REJECTED = "rejected"
    PUBLISHED = "published"
    WITHDRAWN = "withdrawn"


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class AttachmentKind(StrEnum):
    IMAGE = "image"
    FILE = "file"
    FLOOR_PLAN = "floor_plan"
