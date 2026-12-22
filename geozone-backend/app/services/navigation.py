"""导航服务：路径规划（12.1）、手绘路线（12.2）、导航历史（12.3/12.4）。

图构建语义（详细设计 4.5）：
- 室内：space 中心 + door 作为节点；connection（is_open）与 door（非 closed）作为同层边；
  跨层边由 connector.positions 的逐层落点构成（支持多楼层、方向、无障碍与通行方式过滤）。
- 室外：road 几何端点/顶点成边，共享端点坐标自动连通；road.node_refs 为 [起点ref, 终点ref]
  时用引用标识连通（允许端点坐标不重合）；仅 verified 或 status=published 的道路参与默认规划。
- 衔接：建筑入口门（is_entrance=true）投影为 WGS84 门厅节点并连到同层 door 节点；
  入口/终点（户外对象、coord、楼层坐标/室内对象）按最近距离吸附到道路边（≤500m），
  道路内部落点按单行/双行方向拆分边。
- 成本：室内外默认距离（米）；楼梯/坡道/扶梯按系数加权竖向高差；电梯系数 1.0。
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from shapely.geometry import Point
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.exceptions import (
    Forbidden,
    NotFound,
    RouteNoAccessiblePath,
    RouteNotFound,
    ValidationFailed,
)
from app.core.redis import NAV_CACHE_TTL, cache_get, cache_set, nav_graph_key
from app.models.enums import (
    ObjectStatus,
    OpeningStatus,
    PermissionLevel,
    RoadDirection,
    VerificationStatus,
)
from app.models.indoor import Connector, Floor
from app.models.map import MapObject, NavigationHistory, Road, Route
from app.models.user import User
from app.navigation.graph import (
    NavEdge,
    NavGraph,
    NavNode,
    OutdoorRoadEdge,
    attach_outdoor_point,
    euclid_m,
    polyline_length_m,
)
from app.repositories.indoor import FloorRepository
from app.repositories.navigation import (
    IndoorRows,
    NavigationHistoryRepository,
    NavigationRepository,
    RouteRepository,
)
from app.repositories.object import ObjectRepository
from app.repositories.project import ProjectRepository
from app.schemas.common import Page
from app.schemas.navigation import (
    NavigationHistoryItem,
    NavigationPlanRequest,
    NavigationPlanResponse,
    PlanEndpoint,
    RouteCreateRequest,
    RouteOut,
    RoutePoint,
    RouteUpdateRequest,
)
from app.services.permission import PermissionService
from app.spatial.anchor import local_to_wgs84

logger = logging.getLogger("geozone.navigation")

_OUTDOOR_SNAP_MAX_M = 500.0
_DEFAULT_FLOOR_HEIGHT_M = 3.5
_CONNECTOR_COST_FACTOR: dict[str, float] = {
    "stairs": 1.5,
    "ramp": 1.25,
    "escalator": 1.1,
    "elevator": 1.0,
}
_VEHICLE_CONNECTORS = frozenset({"elevator", "ramp"})


# ---------------------------------------------------------------------------
# 端点解析
# ---------------------------------------------------------------------------


@dataclass
class _Resolved:
    project_id: uuid.UUID | None = None
    building_id: uuid.UUID | None = None
    floor: Floor | None = None
    local_x: float | None = None
    local_y: float | None = None
    lng: float | None = None
    lat: float | None = None
    object_id: uuid.UUID | None = None

    @property
    def indoor(self) -> bool:
        return self.floor is not None and self.building_id is not None


@dataclass
class _NavDataset:
    indoor: IndoorRows
    roads: list[tuple[Road, MapObject]]
    floors_by_id: dict[uuid.UUID, Floor]
    levels_by_building: dict[uuid.UUID, dict[int, Floor]]


_NAV_CACHE_VERSION = 1


def _geom_wkt(value: object | None) -> str | None:
    if value is None:
        return None
    try:
        return to_shape(cast("WKBElement | WKTElement", value)).wkt
    except Exception:  # noqa: BLE001 - 损坏几何按空处理
        return None


def _encode_indoor(rows: IndoorRows) -> dict[str, Any]:
    return {
        "v": _NAV_CACHE_VERSION,
        "floors": [
            {
                "id": str(floor.id),
                "building_id": str(floor.building_id),
                "level_index": int(floor.level_index),
                "height_m": float(floor.height_m) if floor.height_m is not None else None,
                "anchor": dict(floor.anchor) if isinstance(floor.anchor, dict) else {},
            }
            for floor in rows.floors
        ],
        "spaces": [
            {
                "object_id": str(space.object_id),
                "floor_id": str(space.floor_id),
                "geom": _geom_wkt(obj.local_geom),
            }
            for space, obj in rows.spaces
        ],
        "doors": [
            {
                "object_id": str(door.object_id),
                "floor_id": str(door.floor_id),
                "space_a_id": str(door.space_a_id) if door.space_a_id is not None else None,
                "space_b_id": str(door.space_b_id) if door.space_b_id is not None else None,
                "opening_status": door.opening_status,
                "is_entrance": bool(door.is_entrance),
                "geom": _geom_wkt(obj.local_geom),
            }
            for door, obj in rows.doors
        ],
        "connections": [
            {
                "floor_id": str(connection.floor_id),
                "space_a_id": str(connection.space_a_id),
                "space_b_id": str(connection.space_b_id),
                "is_open": bool(connection.is_open),
            }
            for connection in rows.connections
        ],
        "connectors": [
            {
                "object_id": str(connector.object_id),
                "building_id": str(connector.building_id),
                "connector_type": connector.connector_type,
                "floor_ids": [int(level) for level in (connector.floor_ids or [])],
                "positions": (
                    connector.positions if isinstance(connector.positions, list) else None
                ),
                "from_pos": (
                    connector.from_pos if isinstance(connector.from_pos, dict) else None
                ),
                "to_pos": (
                    connector.to_pos if isinstance(connector.to_pos, dict) else None
                ),
                "bidirectional": bool(connector.bidirectional),
                "is_open": bool(connector.is_open),
                "accessible": bool(connector.accessible),
            }
            for connector, _obj in rows.connectors
        ],
    }


def _decode_indoor(raw: str) -> IndoorRows:
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("v") != _NAV_CACHE_VERSION:
        raise ValueError("unsupported nav cache version")

    def opt_uuid(value: object) -> uuid.UUID | None:
        return uuid.UUID(str(value)) if value is not None else None

    floors = [
        SimpleNamespace(
            id=uuid.UUID(str(item["id"])),
            building_id=uuid.UUID(str(item["building_id"])),
            level_index=int(item["level_index"]),
            height_m=item.get("height_m"),
            anchor=dict(item.get("anchor") or {}),
        )
        for item in cast(list[dict[str, Any]], data.get("floors") or [])
    ]
    spaces = [
        (
            SimpleNamespace(
                object_id=uuid.UUID(str(item["object_id"])),
                floor_id=uuid.UUID(str(item["floor_id"])),
            ),
            SimpleNamespace(
                local_geom=WKTElement(item["geom"], srid=0) if item.get("geom") else None
            ),
        )
        for item in cast(list[dict[str, Any]], data.get("spaces") or [])
    ]
    doors = [
        (
            SimpleNamespace(
                object_id=uuid.UUID(str(item["object_id"])),
                floor_id=uuid.UUID(str(item["floor_id"])),
                space_a_id=opt_uuid(item.get("space_a_id")),
                space_b_id=opt_uuid(item.get("space_b_id")),
                opening_status=item.get("opening_status"),
                is_entrance=bool(item.get("is_entrance")),
            ),
            SimpleNamespace(
                local_geom=WKTElement(item["geom"], srid=0) if item.get("geom") else None
            ),
        )
        for item in cast(list[dict[str, Any]], data.get("doors") or [])
    ]
    connections = [
        SimpleNamespace(
            floor_id=uuid.UUID(str(item["floor_id"])),
            space_a_id=uuid.UUID(str(item["space_a_id"])),
            space_b_id=uuid.UUID(str(item["space_b_id"])),
            is_open=bool(item.get("is_open")),
        )
        for item in cast(list[dict[str, Any]], data.get("connections") or [])
    ]
    connectors = [
        (
            SimpleNamespace(
                object_id=uuid.UUID(str(item["object_id"])),
                building_id=uuid.UUID(str(item["building_id"])),
                connector_type=item.get("connector_type"),
                floor_ids=[int(level) for level in (item.get("floor_ids") or [])],
                positions=item.get("positions"),
                from_pos=item.get("from_pos"),
                to_pos=item.get("to_pos"),
                bidirectional=bool(item.get("bidirectional")),
                is_open=bool(item.get("is_open")),
                accessible=bool(item.get("accessible")),
            ),
            SimpleNamespace(),
        )
        for item in cast(list[dict[str, Any]], data.get("connectors") or [])
    ]
    return IndoorRows(
        floors=cast("list[Any]", floors),
        spaces=cast("list[Any]", spaces),
        doors=cast("list[Any]", doors),
        connections=cast("list[Any]", connections),
        connectors=cast("list[Any]", connectors),
    )


def _load_indoor_cached(db: Session, building_ids: list[uuid.UUID]) -> IndoorRows:
    """按建筑缓存室内导航数据（nav:pub:building:{id}，TTL 60min）。"""
    if not building_ids:
        return IndoorRows(floors=[], spaces=[], doors=[], connections=[], connectors=[])
    floors: list[Any] = []
    spaces: list[Any] = []
    doors: list[Any] = []
    connections: list[Any] = []
    connectors: list[Any] = []
    for building_id in building_ids:
        key = nav_graph_key(str(building_id))
        rows: IndoorRows | None = None
        cached_raw = cache_get(key)
        if cached_raw is not None:
            try:
                rows = _decode_indoor(cached_raw)
            except Exception:  # noqa: BLE001 - 缓存损坏按 miss 回源
                rows = None
        if rows is None:
            rows = NavigationRepository.load_indoor(db, [building_id])
            try:
                cache_set(key, json.dumps(_encode_indoor(rows), ensure_ascii=False), NAV_CACHE_TTL)
            except Exception:  # noqa: BLE001 - 缓存写入失败不影响规划
                logger.warning("写入导航图缓存失败 building_id=%s", building_id)
        floors.extend(rows.floors)
        spaces.extend(rows.spaces)
        doors.extend(rows.doors)
        connections.extend(rows.connections)
        connectors.extend(rows.connectors)
    return IndoorRows(
        floors=floors,
        spaces=spaces,
        doors=doors,
        connections=connections,
        connectors=connectors,
    )


def _point_from_geom(value: object | None) -> tuple[float, float] | None:
    """几何取代表点：Point 取自身，其余取保证落在几何内的代表点。"""
    if value is None:
        return None
    try:
        shape = to_shape(cast("WKBElement | WKTElement", value))
    except Exception:  # noqa: BLE001 - 损坏几何按无几何处理
        return None
    if shape.is_empty:
        return None
    if shape.geom_type == "Point":
        return float(shape.x), float(shape.y)
    representative = shape.representative_point()
    return float(representative.x), float(representative.y)


def _resolve_endpoint(db: Session, user: User, endpoint: PlanEndpoint) -> _Resolved:
    if endpoint.kind == "object":
        object_id = endpoint.object_id
        if object_id is None:
            raise ValidationFailed("kind=object 需要 object_id")
        obj = ObjectRepository.get(db, object_id)
        if obj is None:
            raise NotFound("对象不存在")
        project = ProjectRepository.get(db, obj.project_id)
        if project is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.VIEW.value)
        if obj.floor_id is not None:
            floor = FloorRepository.get(db, obj.floor_id)
            if floor is None:
                raise NotFound("楼层不存在")
            point = _point_from_geom(obj.local_geom)
            if point is None:
                raise ValidationFailed("对象缺少本地几何，无法参与路径规划")
            return _Resolved(
                project_id=obj.project_id,
                building_id=floor.building_id,
                floor=floor,
                local_x=point[0],
                local_y=point[1],
                object_id=obj.id,
            )
        point = _point_from_geom(obj.geom)
        if point is None:
            raise ValidationFailed("对象缺少几何，无法参与路径规划")
        return _Resolved(
            project_id=obj.project_id,
            lng=point[0],
            lat=point[1],
            object_id=obj.id,
        )

    if endpoint.kind == "coord":
        if endpoint.lng is None or endpoint.lat is None:
            raise ValidationFailed("kind=coord 需要 lat 与 lng")
        return _Resolved(lng=endpoint.lng, lat=endpoint.lat)

    floor_id = endpoint.floor_id
    if floor_id is None or endpoint.x is None or endpoint.y is None:
        raise ValidationFailed("楼层坐标端点需要 floor_id、x、y")
    floor = FloorRepository.get(db, floor_id)
    if floor is None:
        raise NotFound("楼层不存在")
    building_obj = ObjectRepository.get(db, floor.building_id)
    if building_obj is None:
        raise NotFound("建筑不存在")
    PermissionService.require_object(db, building_obj, user, PermissionLevel.VIEW.value)
    return _Resolved(
        project_id=building_obj.project_id,
        building_id=floor.building_id,
        floor=floor,
        local_x=endpoint.x,
        local_y=endpoint.y,
    )


def _load_dataset(
    db: Session, user: User, origin: _Resolved, destination: _Resolved
) -> _NavDataset:
    building_ids = {
        item.building_id
        for item in (origin, destination)
        if item.building_id is not None
    }
    target_projects = {
        item.project_id
        for item in (origin, destination)
        if item.project_id is not None
    }
    workspace_roles = PermissionService.user_workspace_roles(db, user.id)
    workspace_ids = list(workspace_roles)
    accessible_ids = set(PermissionService.accessible_project_ids(db, user.id))
    scope_projects = target_projects if target_projects else accessible_ids

    object_visible = PermissionService.accessible_object_condition(user.id, workspace_ids)
    if accessible_ids:
        road_visible: Any = or_(MapObject.project_id.in_(accessible_ids), object_visible)
    else:
        road_visible = object_visible

    indoor = _load_indoor_cached(db, list(building_ids))
    roads = NavigationRepository.load_roads(db, list(scope_projects), road_visible)
    floors_by_id: dict[uuid.UUID, Floor] = {}
    levels_by_building: dict[uuid.UUID, dict[int, Floor]] = {}
    for floor in indoor.floors:
        floors_by_id[floor.id] = floor
        levels_by_building.setdefault(floor.building_id, {})[floor.level_index] = floor
    return _NavDataset(
        indoor=indoor,
        roads=roads,
        floors_by_id=floors_by_id,
        levels_by_building=levels_by_building,
    )


# ---------------------------------------------------------------------------
# 图构建辅助
# ---------------------------------------------------------------------------


def _connector_positions(connector: Connector) -> list[tuple[int, float, float]]:
    positions: list[tuple[int, float, float]] = []
    raw = connector.positions if isinstance(connector.positions, list) else []
    for item in raw:
        if not isinstance(item, dict):
            continue
        if not {"level_index", "x", "y"} <= set(item):
            continue
        try:
            positions.append((int(item["level_index"]), float(item["x"]), float(item["y"])))
        except (TypeError, ValueError):
            continue
    if positions:
        return positions
    floor_ids = list(connector.floor_ids or [])
    if len(floor_ids) < 2:
        return positions
    for level, raw_pos in ((floor_ids[0], connector.from_pos), (floor_ids[-1], connector.to_pos)):
        if isinstance(raw_pos, dict) and "x" in raw_pos and "y" in raw_pos:
            try:
                positions.append((int(level), float(raw_pos["x"]), float(raw_pos["y"])))
            except (TypeError, ValueError):
                continue
    return positions


def _vertical_gap_m(levels: dict[int, Floor], level_a: int, level_b: int) -> float:
    if level_a == level_b:
        return 0.0
    low, high = (level_a, level_b) if level_a < level_b else (level_b, level_a)
    gap_floors = [levels[level] for level in sorted(levels) if low <= level < high]
    if not gap_floors:
        return max(1, high - low) * _DEFAULT_FLOOR_HEIGHT_M
    total = 0.0
    for floor in gap_floors:
        total += (
            float(floor.height_m)
            if floor.height_m is not None
            else _DEFAULT_FLOOR_HEIGHT_M
        )
    return total


def _road_allows_mode(road: Road, travel_mode: str) -> bool:
    access_mode = road.access_mode
    if not access_mode:
        return True
    if travel_mode == "vehicle":
        return access_mode in ("vehicle", "both")
    return access_mode in ("foot", "both")


def _road_endpoint_node(
    graph: NavGraph, coord: tuple[float, float], reference: object
) -> str:
    if isinstance(reference, str) and reference.strip():
        node_id = f"roadref:{reference.strip()}"
    else:
        node_id = f"coord:{round(coord[0], 6):.6f}:{round(coord[1], 6):.6f}"
    if node_id not in graph.nodes:
        graph.add_node(
            NavNode(id=node_id, crs="wgs84", floor_id=None, x=coord[0], y=coord[1])
        )
    return node_id


def _nearest_floor_node(
    graph: NavGraph,
    floor_nodes: dict[str, list[str]],
    floor_id: str,
    x: float,
    y: float,
) -> str | None:
    best_id: str | None = None
    best_distance = float("inf")
    for node_id in floor_nodes.get(floor_id, []):
        node = graph.nodes.get(node_id)
        if node is None:
            continue
        distance = euclid_m(x, y, node.x, node.y)
        if distance < best_distance:
            best_distance = distance
            best_id = node_id
    return best_id


def _add_indoor_edge(
    graph: NavGraph,
    src: str,
    dst: str,
    weight: float,
    floor_id: str,
) -> None:
    node_src = graph.nodes[src]
    node_dst = graph.nodes[dst]
    graph.add_edge(
        src,
        dst,
        weight,
        "indoor",
        bidirectional=True,
        floor_id=floor_id,
        points=[[node_src.x, node_src.y], [node_dst.x, node_dst.y]],
    )


# ---------------------------------------------------------------------------
# 图构建（每次规划运行时构建）
# ---------------------------------------------------------------------------


def _assemble(
    dataset: _NavDataset,
    origin: _Resolved,
    destination: _Resolved,
    travel_mode: str,
    accessible_only: bool,
) -> tuple[NavGraph, str, str, list[str]]:
    graph = NavGraph()
    warnings: list[str] = []
    floors_by_id = dataset.floors_by_id
    levels_by_building = dataset.levels_by_building
    floor_nodes: dict[str, list[str]] = defaultdict(list)
    space_nodes: dict[uuid.UUID, str] = {}
    door_nodes: dict[uuid.UUID, str] = {}

    # 1) 室内空间节点（space 本地几何代表点）
    for space, obj in dataset.indoor.spaces:
        floor = floors_by_id.get(space.floor_id)
        if floor is None:
            continue
        point = _point_from_geom(obj.local_geom)
        if point is None:
            continue
        node_id = f"space:{space.object_id}"
        graph.add_node(
            NavNode(id=node_id, crs="local", floor_id=str(floor.id), x=point[0], y=point[1])
        )
        floor_nodes[str(floor.id)].append(node_id)
        space_nodes[space.object_id] = node_id

    # 2) 门节点（closed 的门不连边，但仍可作为端点存在）
    for door, obj in dataset.indoor.doors:
        floor = floors_by_id.get(door.floor_id)
        if floor is None:
            continue
        point = _point_from_geom(obj.local_geom)
        if point is None:
            continue
        node_id = f"door:{door.object_id}"
        graph.add_node(
            NavNode(id=node_id, crs="local", floor_id=str(floor.id), x=point[0], y=point[1])
        )
        floor_nodes[str(floor.id)].append(node_id)
        door_nodes[door.object_id] = node_id
        if door.opening_status == OpeningStatus.CLOSED.value:
            continue
        for space_id in (door.space_a_id, door.space_b_id):
            if space_id is None:
                continue
            space_node_id = space_nodes.get(space_id)
            if space_node_id is None:
                continue
            space_node = graph.nodes[space_node_id]
            if space_node.floor_id != str(floor.id):
                continue
            _add_indoor_edge(
                graph,
                node_id,
                space_node_id,
                euclid_m(point[0], point[1], space_node.x, space_node.y),
                str(floor.id),
            )

    # 3) 同层连接（is_open）
    for connection in dataset.indoor.connections:
        if not connection.is_open:
            continue
        floor_id = str(connection.floor_id)
        node_a = space_nodes.get(connection.space_a_id)
        node_b = space_nodes.get(connection.space_b_id)
        if node_a is None or node_b is None:
            continue
        if graph.nodes[node_a].floor_id != floor_id or graph.nodes[node_b].floor_id != floor_id:
            continue
        a, b = graph.nodes[node_a], graph.nodes[node_b]
        _add_indoor_edge(graph, node_a, node_b, euclid_m(a.x, a.y, b.x, b.y), floor_id)

    # 4) 跨层连接器（每个落点成节点，逐层对之间建跨层边）
    for connector, _obj in dataset.indoor.connectors:
        if not connector.is_open:
            continue
        if accessible_only and not connector.accessible:
            continue
        if travel_mode == "vehicle" and connector.connector_type not in _VEHICLE_CONNECTORS:
            continue
        levels = levels_by_building.get(connector.building_id, {})
        usable: list[tuple[int, str]] = []
        for level, x, y in _connector_positions(connector):
            floor = levels.get(level)
            if floor is None:
                continue
            node_id = f"conn:{connector.object_id}:{level}"
            if node_id in graph.nodes:
                continue
            graph.add_node(
                NavNode(id=node_id, crs="local", floor_id=str(floor.id), x=x, y=y)
            )
            usable.append((level, node_id))
            nearest = _nearest_floor_node(graph, floor_nodes, str(floor.id), x, y)
            if nearest is not None:
                nearest_node = graph.nodes[nearest]
                _add_indoor_edge(
                    graph,
                    node_id,
                    nearest,
                    euclid_m(x, y, nearest_node.x, nearest_node.y),
                    str(floor.id),
                )
            floor_nodes[str(floor.id)].append(node_id)
        factor = _CONNECTOR_COST_FACTOR.get(connector.connector_type, 1.0)
        for index_i in range(len(usable)):
            for index_j in range(index_i + 1, len(usable)):
                level_i, node_i = usable[index_i]
                level_j, node_j = usable[index_j]
                conn_node_a = graph.nodes[node_i]
                conn_node_b = graph.nodes[node_j]
                horizontal = euclid_m(
                    conn_node_a.x, conn_node_a.y, conn_node_b.x, conn_node_b.y
                )
                vertical = _vertical_gap_m(levels, level_i, level_j)
                weight = horizontal + vertical * factor
                graph.add_edge(
                    node_i,
                    node_j,
                    weight,
                    "connector",
                    bidirectional=connector.bidirectional,
                    connector_type=connector.connector_type,
                    from_level=level_i,
                    to_level=level_j,
                )

    # 5) 建筑入口门 → WGS84 门厅节点（衔接室内外）
    portal_attachments: list[tuple[str, float, float]] = []
    for door, _obj in dataset.indoor.doors:
        if not door.is_entrance:
            continue
        if door.opening_status == OpeningStatus.CLOSED.value:
            continue
        door_node_id = door_nodes.get(door.object_id)
        floor = floors_by_id.get(door.floor_id)
        if door_node_id is None or floor is None:
            continue
        door_node = graph.nodes[door_node_id]
        try:
            wgs = local_to_wgs84(floor.anchor, Point(door_node.x, door_node.y))
        except ValueError:
            continue
        portal_id = f"portal:{door.object_id}"
        graph.add_node(
            NavNode(
                id=portal_id,
                crs="wgs84",
                floor_id=None,
                x=float(wgs.x),
                y=float(wgs.y),
            )
        )
        graph.add_edge(door_node_id, portal_id, 0.0, "portal", bidirectional=True)
        portal_attachments.append((portal_id, float(wgs.x), float(wgs.y)))

    # 6) 室外道路边
    road_edges: list[OutdoorRoadEdge] = []
    excluded_unverified = False
    for road, obj in dataset.roads:
        verified = road.verified_status != VerificationStatus.UNVERIFIED.value
        published = obj.status == ObjectStatus.PUBLISHED.value
        if not (verified or published):
            if road.verified_status == VerificationStatus.UNVERIFIED.value:
                excluded_unverified = True
            continue
        if not _road_allows_mode(road, travel_mode):
            continue
        try:
            geom = to_shape(cast("WKBElement | WKTElement", obj.geom))
        except Exception:  # noqa: BLE001 - 损坏几何跳过
            continue
        if geom.is_empty:
            continue
        if geom.geom_type == "LineString":
            lines = [geom]
        elif geom.geom_type == "MultiLineString":
            lines = list(geom.geoms)
        else:
            continue
        references = road.node_refs if isinstance(road.node_refs, list) else []
        start_ref = references[0] if len(references) >= 2 else None
        end_ref = references[-1] if len(references) >= 2 else None
        forward = road.direction != RoadDirection.ONE_WAY_BACKWARD.value
        backward = road.direction != RoadDirection.ONE_WAY_FORWARD.value
        for line in lines:
            coords = [(float(x), float(y)) for x, y in line.coords]
            if len(coords) < 2:
                continue
            start_node = _road_endpoint_node(graph, coords[0], start_ref)
            end_node = _road_endpoint_node(graph, coords[-1], end_ref)
            if start_node == end_node:
                continue
            length = polyline_length_m(coords)
            if length <= 0:
                continue
            if forward and backward:
                graph.add_edge(
                    start_node,
                    end_node,
                    length,
                    "outdoor",
                    bidirectional=True,
                    points=[list(c) for c in coords],
                )
            elif forward:
                graph.add_edge(
                    start_node,
                    end_node,
                    length,
                    "outdoor",
                    points=[list(c) for c in coords],
                )
            else:
                graph.add_edge(
                    end_node,
                    start_node,
                    length,
                    "outdoor",
                    points=[list(c) for c in reversed(coords)],
                )
            road_edges.append(
                OutdoorRoadEdge(
                    start_node=start_node,
                    end_node=end_node,
                    points=coords,
                    forward=forward,
                    backward=backward,
                )
            )
    if excluded_unverified:
        warnings.append("部分道路未经核实")

    # 7) 门厅与端点吸附到室外路网
    for portal_id, lng, lat in portal_attachments:
        attach_outdoor_point(
            graph, portal_id, lng, lat, road_edges, max_distance_m=_OUTDOOR_SNAP_MAX_M
        )

    def terminal_node(resolved: _Resolved, role: str) -> str:
        if resolved.indoor:
            assert resolved.floor is not None
            floor_id = str(resolved.floor.id)
            x = float(resolved.local_x or 0.0)
            y = float(resolved.local_y or 0.0)
            if resolved.object_id is not None:
                if resolved.object_id in space_nodes:
                    return space_nodes[resolved.object_id]
                if resolved.object_id in door_nodes:
                    return door_nodes[resolved.object_id]
            node_id = f"term:{role}"
            graph.add_node(
                NavNode(id=node_id, crs="local", floor_id=floor_id, x=x, y=y)
            )
            nearest = _nearest_floor_node(graph, floor_nodes, floor_id, x, y)
            if nearest is not None:
                nearest_node = graph.nodes[nearest]
                _add_indoor_edge(
                    graph,
                    node_id,
                    nearest,
                    euclid_m(x, y, nearest_node.x, nearest_node.y),
                    floor_id,
                )
            return node_id
        lng = float(resolved.lng or 0.0)
        lat = float(resolved.lat or 0.0)
        node_id = f"term:{role}"
        graph.add_node(NavNode(id=node_id, crs="wgs84", floor_id=None, x=lng, y=lat))
        attach_outdoor_point(
            graph, node_id, lng, lat, road_edges, max_distance_m=_OUTDOOR_SNAP_MAX_M
        )
        return node_id

    source_node = terminal_node(origin, "origin")
    target_node = terminal_node(destination, "destination")
    return graph, source_node, target_node, warnings


def _assemble_steps(graph: NavGraph, path_edges: list[NavEdge]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        coordinates = [[float(p[0]), float(p[1])] for p in current["points"]]
        if current["kind"] == "outdoor":
            steps.append(
                {
                    "kind": "outdoor",
                    "geometry": {"type": "LineString", "coordinates": coordinates},
                }
            )
        else:
            steps.append(
                {
                    "kind": "indoor",
                    "floor_id": current["floor_id"],
                    "local_geometry": {"type": "LineString", "coordinates": coordinates},
                }
            )
        current = None

    for edge in path_edges:
        if edge.kind == "portal":
            flush()
            continue
        if edge.kind == "connector":
            flush()
            steps.append(
                {
                    "kind": "connector",
                    "connector_type": edge.meta["connector_type"],
                    "from_level": edge.meta["from_level"],
                    "to_level": edge.meta["to_level"],
                }
            )
            continue
        points = edge.meta.get("points")
        if not points:
            src, dst = graph.nodes[edge.src], graph.nodes[edge.dst]
            points = [[src.x, src.y], [dst.x, dst.y]]
        if edge.kind == "indoor":
            floor_id = edge.meta["floor_id"]
            if (
                current is None
                or current["kind"] != "indoor"
                or current["floor_id"] != floor_id
            ):
                flush()
                current = {
                    "kind": "indoor",
                    "floor_id": floor_id,
                    "points": [list(p) for p in points],
                }
            else:
                current["points"].extend(list(p) for p in points[1:])
        else:
            if current is None or current["kind"] != "outdoor":
                flush()
                current = {"kind": "outdoor", "points": [list(p) for p in points]}
            else:
                current["points"].extend(list(p) for p in points[1:])
    flush()
    return steps


def _find_route(
    dataset: _NavDataset,
    origin: _Resolved,
    destination: _Resolved,
    travel_mode: str,
    accessible_only: bool,
) -> tuple[list[dict[str, Any]], float, list[str]] | None:
    graph, source_node, target_node, warnings = _assemble(
        dataset, origin, destination, travel_mode, accessible_only
    )
    result = graph.shortest_path(source_node, target_node)
    if result is None:
        return None
    _nodes, edges, total = result
    return _assemble_steps(graph, edges), round(total, 1), warnings


# ---------------------------------------------------------------------------
# 12.1 路径规划
# ---------------------------------------------------------------------------


class NavigationService:
    @staticmethod
    def plan(db: Session, user: User, request: NavigationPlanRequest) -> NavigationPlanResponse:
        origin = _resolve_endpoint(db, user, request.origin)
        destination = _resolve_endpoint(db, user, request.destination)
        dataset = _load_dataset(db, user, origin, destination)

        found = _find_route(
            dataset,
            origin,
            destination,
            request.travel_mode,
            accessible_only=request.accessible_only,
        )
        if found is None:
            if request.accessible_only:
                fallback = _find_route(
                    dataset, origin, destination, request.travel_mode, accessible_only=False
                )
                if fallback is not None:
                    raise RouteNoAccessiblePath()
            raise RouteNotFound()
        steps, distance_m, warnings = found
        response = NavigationPlanResponse.model_validate(
            {"distance_m": distance_m, "steps": steps, "warnings": warnings}
        )

        # 详细设计 4.5：规划成功写入历史；写失败不阻塞响应
        try:
            NavigationHistoryRepository.add(
                db,
                NavigationHistory(
                    user_id=user.id,
                    request=request.model_dump(mode="json", exclude_none=True),
                    result_summary={
                        "distance_m": distance_m,
                        "step_count": len(response.steps),
                    },
                ),
            )
            db.commit()
        except Exception:  # noqa: BLE001 - 历史记录失败不影响规划结果
            db.rollback()
            logger.warning("写入导航历史失败 user_id=%s", user.id)
        return response


# ---------------------------------------------------------------------------
# 12.2 手绘路线
# ---------------------------------------------------------------------------


def _normalize_route_points(
    db: Session, project_id: uuid.UUID, points: list[RoutePoint]
) -> list[dict[str, Any]]:
    floor_ids = {point.floor_id for point in points if point.floor_id is not None}
    for floor_id in floor_ids:
        floor = FloorRepository.get(db, floor_id)
        building_obj = ObjectRepository.get(db, floor.building_id) if floor else None
        if floor is None or building_obj is None or building_obj.project_id != project_id:
            raise ValidationFailed(
                "points.floor_id 必须属于该项目且楼层存在",
                details={"floor_id": str(floor_id)},
            )
    normalized: list[dict[str, Any]] = []
    for point in points:
        item: dict[str, Any] = {"lat": point.lat, "lng": point.lng}
        if point.floor_id is not None:
            item["floor_id"] = str(point.floor_id)
        normalized.append(item)
    return normalized


def _route_out(route: Route) -> RouteOut:
    points = cast(list[dict[str, Any]], route.points or [])
    return RouteOut(
        id=route.id,
        project_id=route.project_id,
        name=route.name,
        travel_mode=route.travel_mode,
        points=points,
        is_navigable=route.is_navigable,
        created_by=route.created_by,
        created_at=route.created_at,
        updated_at=route.updated_at,
    )


class RouteService:
    @staticmethod
    def list_routes(db: Session, user: User, project_id: uuid.UUID) -> list[RouteOut]:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        return [_route_out(route) for route in RouteRepository.list_for_project(db, project_id)]

    @staticmethod
    def create_route(
        db: Session, user: User, project_id: uuid.UUID, payload: RouteCreateRequest
    ) -> RouteOut:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        points = _normalize_route_points(db, project_id, payload.points)
        route = Route(
            project_id=project_id,
            name=payload.name,
            travel_mode=payload.travel_mode,
            points=points,
            is_navigable=False,
            created_by=user.id,
        )
        RouteRepository.add(db, route)
        db.commit()
        db.refresh(route)
        return _route_out(route)

    @staticmethod
    def update_route(
        db: Session, user: User, route_id: uuid.UUID, payload: RouteUpdateRequest
    ) -> RouteOut:
        route = RouteRepository.get(db, route_id)
        if route is None:
            raise NotFound("路线不存在")
        project = ProjectRepository.get(db, route.project_id)
        if project is None:
            raise NotFound("路线不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        fields_set = payload.model_fields_set
        if "name" in fields_set:
            if payload.name is None:
                raise ValidationFailed("name 不能为空")
            route.name = payload.name
        if "travel_mode" in fields_set:
            if payload.travel_mode is None:
                raise ValidationFailed("travel_mode 不能为空")
            route.travel_mode = payload.travel_mode
        if "points" in fields_set:
            if payload.points is None:
                raise ValidationFailed("points 不能为空")
            route.points = _normalize_route_points(db, route.project_id, payload.points)
        route.is_navigable = False
        db.commit()
        db.refresh(route)
        return _route_out(route)

    @staticmethod
    def delete_route(db: Session, user: User, route_id: uuid.UUID) -> None:
        route = RouteRepository.get(db, route_id)
        if route is None:
            raise NotFound("路线不存在")
        project = ProjectRepository.get(db, route.project_id)
        if project is None:
            raise NotFound("路线不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        route.deleted_at = datetime.now(UTC)
        db.commit()


# ---------------------------------------------------------------------------
# 12.3 / 12.4 导航历史
# ---------------------------------------------------------------------------


class NavigationHistoryService:
    @staticmethod
    def list_history(
        db: Session, user: User, page: int, page_size: int
    ) -> Page[NavigationHistoryItem]:
        rows, total = NavigationHistoryRepository.list_for_user(
            db, user.id, page=page, page_size=page_size
        )
        items = [
            NavigationHistoryItem(
                id=row.id,
                request=cast(dict[str, Any], row.request or {}),
                result_summary=cast(dict[str, Any] | None, row.result_summary),
                created_at=row.created_at,
            )
            for row in rows
        ]
        return Page(items=items, page=page, page_size=page_size, total=total)

    @staticmethod
    def delete_history(db: Session, user: User, history_id: uuid.UUID) -> None:
        item = NavigationHistoryRepository.get(db, history_id)
        if item is None:
            raise NotFound("导航记录不存在")
        if item.user_id != user.id:
            raise Forbidden("无权删除他人的导航记录")
        db.delete(item)
        db.commit()
