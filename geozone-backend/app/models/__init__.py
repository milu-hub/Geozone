"""全部 ORM 模型（28 张表，对应详细设计 3.3）。

导入本包即把所有模型注册到 Base.metadata（Alembic autogenerate 依赖）。
"""

from app.models.attachment import Attachment
from app.models.governance import (
    Contribution,
    EditLog,
    MapVersion,
    ObjectVersion,
    Permission,
    Review,
)
from app.models.indoor import Building, Connection, Connector, Door, Floor, Space
from app.models.map import (
    AttributeDefinition,
    MapLayer,
    MapObject,
    MapProject,
    MapTemplate,
    NavigationHistory,
    ObjectType,
    Region,
    Road,
    Route,
)
from app.models.user import Favorite, RefreshToken, User, Workspace, WorkspaceMember

__all__ = [
    # 身份与工作台
    "User",
    "RefreshToken",
    "Workspace",
    "WorkspaceMember",
    "Favorite",
    # 地图结构（室外）
    "MapProject",
    "Region",
    "MapLayer",
    "ObjectType",
    "AttributeDefinition",
    "MapObject",
    "Road",
    "Route",
    "MapTemplate",
    "NavigationHistory",
    # 室内结构
    "Building",
    "Floor",
    "Space",
    "Door",
    "Connector",
    "Connection",
    # 协作与治理
    "Permission",
    "MapVersion",
    "EditLog",
    "ObjectVersion",
    "Contribution",
    "Review",
    # 附件
    "Attachment",
]
