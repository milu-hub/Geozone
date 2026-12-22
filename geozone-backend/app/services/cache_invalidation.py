"""业务缓存失效链路（详细设计 6.2 / 7.2）。

统一在此处拼装并清理 Redis key，避免各服务散落 key 规则：
- 对象详情：obj:u:{uid}:{obj} / obj:g:{ws}:{obj}（按 object_id 扫描清理）
- 项目分块查询：obj:g:{ws}:bbox:*（对象写后按工作空间前缀清理）
- 权限判断：auth:g:{ws}:perm:*（ACL / 成员 / 对象可见性变化后清理）
- 导航图：nav:pub:building:{id}（室内数据写后清理）
Redis 不可用时删除函数内部吞掉异常，靠 TTL 上限兜底。
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.redis import (
    cache_delete,
    cache_delete_pattern,
    cache_delete_prefix,
    group_scope,
    make_key,
    nav_graph_key,
)
from app.models.indoor import Building, Connector, Floor
from app.models.map import MapObject
from app.repositories.project import ProjectRepository


def workspace_permission_prefix(workspace_id: uuid.UUID | str) -> str:
    return make_key("auth", group_scope(str(workspace_id)), "perm") + ":"


def workspace_chunk_prefix(workspace_id: uuid.UUID | str) -> str:
    return make_key("obj", group_scope(str(workspace_id)), "bbox") + ":"


def invalidate_workspace_permission_cache(workspace_id: uuid.UUID | str) -> int:
    return cache_delete_prefix(workspace_permission_prefix(workspace_id))


def invalidate_workspace_chunk_cache(workspace_id: uuid.UUID | str) -> int:
    return cache_delete_prefix(workspace_chunk_prefix(workspace_id))


def invalidate_object_detail_cache(object_id: uuid.UUID | str) -> int:
    # scope 为 u:{uid} 或 g:{ws}；* 同时匹配两种作用域
    return cache_delete_pattern(make_key("obj", "*", str(object_id)))


def invalidate_nav_cache(building_id: uuid.UUID | str) -> int:
    return cache_delete(nav_graph_key(str(building_id)))


def invalidate_object_write_caches(
    db: Session,
    project_id: uuid.UUID,
    objects: list[MapObject],
) -> None:
    """对象写入后的统一失效：详情、项目分块、权限结果、关联建筑导航图。"""
    for obj in objects:
        invalidate_object_detail_cache(obj.id)
    project = ProjectRepository.get(db, project_id)
    if project is not None:
        invalidate_workspace_chunk_cache(project.workspace_id)
        invalidate_workspace_permission_cache(project.workspace_id)

    building_ids: set[uuid.UUID] = set()
    for obj in objects:
        if obj.floor_id is not None:
            floor = db.get(Floor, obj.floor_id)
            if floor is not None:
                building_ids.add(floor.building_id)
        connector = db.get(Connector, obj.id)
        if connector is not None:
            building_ids.add(connector.building_id)
        building = db.get(Building, obj.id)
        if building is not None:
            building_ids.add(building.object_id)
    for building_id in building_ids:
        invalidate_nav_cache(building_id)
