"""运行时导航图与最短路（详细设计 4.5）。

- 室内节点坐标为楼层本地米制 (x, y)；室外节点坐标为 WGS84 (lng, lat)。
- 图在每次规划时运行时构建，不落库；最短路用标准库 heapq 实现 Dijkstra（不引入 networkx）。
- 边携带 kind（indoor / outdoor / connector / portal）与路线步骤装配所需的 meta
  （points / floor_id / connector_type / from_level / to_level）。
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field
from typing import Any

EARTH_RADIUS_M = 6_371_008.8
_METERS_PER_DEG_LAT = math.pi * EARTH_RADIUS_M / 180.0


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    """WGS84 两点球面距离（米）。"""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def euclid_m(x1: float, y1: float, x2: float, y2: float) -> float:
    """室内本地平面欧氏距离（米）。"""
    return math.hypot(x2 - x1, y2 - y1)


def cumulative_lengths_m(points: list[tuple[float, float]]) -> list[float]:
    """折线各顶点累计长度（米）；cumulative[0] = 0。"""
    cumulative = [0.0]
    for index in range(1, len(points)):
        cumulative.append(
            cumulative[-1]
            + haversine_m(
                points[index - 1][0],
                points[index - 1][1],
                points[index][0],
                points[index][1],
            )
        )
    return cumulative


def polyline_length_m(points: list[tuple[float, float]]) -> float:
    if len(points) < 2:
        return 0.0
    return cumulative_lengths_m(points)[-1]


@dataclass(frozen=True, slots=True)
class PolylineSnap:
    """点 P 到 WGS84 折线的最近投影。"""

    lng: float
    lat: float
    distance_m: float
    arc_m: float
    total_m: float
    from_start: list[tuple[float, float]]
    to_end: list[tuple[float, float]]


def _append_unique(
    points: list[tuple[float, float]], point: tuple[float, float]
) -> None:
    if points and abs(points[-1][0] - point[0]) < 1e-9 and abs(points[-1][1] - point[1]) < 1e-9:
        return
    points.append(point)


def snap_to_polyline(
    points: list[tuple[float, float]], lng: float, lat: float
) -> PolylineSnap:
    """把 WGS84 点投影到折线最近位置；给出投影点、垂距、弧长与两段子折线。

    在 P 的局部等距平面（米）内计算垂足，适合数百米~公里级城市道路尺度。
    """
    if len(points) < 2:
        raise ValueError("折线至少需要 2 个点")
    cumulative = cumulative_lengths_m(points)
    total = cumulative[-1]
    meters_per_deg_lng = max(1e-6, _METERS_PER_DEG_LAT * math.cos(math.radians(lat)))

    def to_local(point: tuple[float, float]) -> tuple[float, float]:
        return (
            (point[0] - lng) * meters_per_deg_lng,
            (point[1] - lat) * _METERS_PER_DEG_LAT,
        )

    best_index = 0
    best_t = 0.0
    best_planar = math.inf
    for index in range(len(points) - 1):
        x1, y1 = to_local(points[index])
        x2, y2 = to_local(points[index + 1])
        dx, dy = x2 - x1, y2 - y1
        denominator = dx * dx + dy * dy
        if denominator <= 1e-18:
            t = 0.0
        else:
            t = -(x1 * dx + y1 * dy) / denominator
            t = max(0.0, min(1.0, t))
        cx = x1 + t * dx
        cy = y1 + t * dy
        planar = math.hypot(cx, cy)
        if planar < best_planar:
            best_planar = planar
            best_index = index
            best_t = t

    x1, y1 = to_local(points[best_index])
    x2, y2 = to_local(points[best_index + 1])
    snap_lng = lng + (x1 + best_t * (x2 - x1)) / meters_per_deg_lng
    snap_lat = lat + (y1 + best_t * (y2 - y1)) / _METERS_PER_DEG_LAT
    segment_length = cumulative[best_index + 1] - cumulative[best_index]
    arc_m = cumulative[best_index] + best_t * segment_length
    distance_m = haversine_m(lng, lat, snap_lng, snap_lat)

    from_start: list[tuple[float, float]] = []
    for point in points[: best_index + 1]:
        _append_unique(from_start, point)
    _append_unique(from_start, (snap_lng, snap_lat))
    to_end: list[tuple[float, float]] = []
    _append_unique(to_end, (snap_lng, snap_lat))
    for point in points[best_index + 1 :]:
        _append_unique(to_end, point)

    return PolylineSnap(
        lng=snap_lng,
        lat=snap_lat,
        distance_m=distance_m,
        arc_m=arc_m,
        total_m=total,
        from_start=from_start,
        to_end=to_end,
    )


@dataclass(slots=True)
class NavNode:
    id: str
    crs: str  # "local"（室内米制）| "wgs84"
    floor_id: str | None
    x: float  # local x 或 lng
    y: float  # local y 或 lat


@dataclass(slots=True)
class NavEdge:
    src: str
    dst: str
    weight: float
    kind: str  # indoor | outdoor | connector | portal
    meta: dict[str, Any] = field(default_factory=dict)


class NavGraph:
    def __init__(self) -> None:
        self.nodes: dict[str, NavNode] = {}
        self._adj: dict[str, list[tuple[str, float, NavEdge]]] = {}

    def add_node(self, node: NavNode) -> NavNode:
        existing = self.nodes.get(node.id)
        if existing is not None:
            return existing
        self.nodes[node.id] = node
        self._adj.setdefault(node.id, [])
        return node

    def add_edge(
        self,
        src: str,
        dst: str,
        weight: float,
        kind: str,
        *,
        bidirectional: bool = False,
        **meta: Any,
    ) -> None:
        if src not in self.nodes or dst not in self.nodes:
            raise KeyError("边的端点节点必须先存在")
        edge = NavEdge(src=src, dst=dst, weight=float(weight), kind=kind, meta=dict(meta))
        self._adj[src].append((dst, edge.weight, edge))
        if bidirectional:
            reverse_meta = dict(meta)
            points = reverse_meta.get("points")
            if isinstance(points, list):
                reverse_meta["points"] = list(reversed(points))
            if "from_level" in reverse_meta and "to_level" in reverse_meta:
                reverse_meta["from_level"], reverse_meta["to_level"] = (
                    reverse_meta["to_level"],
                    reverse_meta["from_level"],
                )
            reverse = NavEdge(
                src=dst, dst=src, weight=float(weight), kind=kind, meta=reverse_meta
            )
            self._adj[dst].append((src, reverse.weight, reverse))

    def shortest_path(
        self, source: str, target: str
    ) -> tuple[list[str], list[NavEdge], float] | None:
        """Dijkstra 最短路；返回 (节点序列, 边序列, 总权重) 或 None。"""
        if source not in self.nodes or target not in self.nodes:
            return None
        if source == target:
            return [source], [], 0.0
        counter = itertools.count()
        distances: dict[str, float] = {source: 0.0}
        previous: dict[str, tuple[str, NavEdge]] = {}
        heap: list[tuple[float, int, str]] = [(0.0, next(counter), source)]
        while heap:
            distance, _, node = heapq.heappop(heap)
            if distance > distances.get(node, math.inf) + 1e-12:
                continue
            if node == target:
                break
            for nxt, weight, edge in self._adj.get(node, []):
                candidate = distance + weight
                if candidate < distances.get(nxt, math.inf) - 1e-12:
                    distances[nxt] = candidate
                    previous[nxt] = (node, edge)
                    heapq.heappush(heap, (candidate, next(counter), nxt))
        if target not in distances:
            return None
        edges: list[NavEdge] = []
        nodes: list[str] = [target]
        cursor = target
        while cursor != source:
            parent, edge = previous[cursor]
            edges.append(edge)
            nodes.append(parent)
            cursor = parent
        edges.reverse()
        nodes.reverse()
        return nodes, edges, distances[target]


@dataclass(slots=True)
class OutdoorRoadEdge:
    """参与导航的室外道路有向性描述（几何起点 → 终点）。"""

    start_node: str
    end_node: str
    points: list[tuple[float, float]]
    forward: bool
    backward: bool


_SNAP_EPS_M = 1e-3


def attach_outdoor_point(
    graph: NavGraph,
    node_id: str,
    lng: float,
    lat: float,
    road_edges: list[OutdoorRoadEdge],
    *,
    max_distance_m: float = 500.0,
) -> bool:
    """把室外点（起点/终点/建筑入口）接入最近道路边。

    投影落在道路内部时新增落点节点并按道路方向拆分边（支持单行道）；
    落在端点时直接与端点节点相连。垂距超过 max_distance_m 视为不可达，返回 False。
    """
    best_edge: OutdoorRoadEdge | None = None
    best_snap: PolylineSnap | None = None
    for edge in road_edges:
        try:
            snap = snap_to_polyline(edge.points, lng, lat)
        except ValueError:
            continue
        if snap.distance_m > max_distance_m:
            continue
        if best_snap is None or snap.distance_m < best_snap.distance_m:
            best_edge, best_snap = edge, snap

    if best_edge is None or best_snap is None:
        return False

    node = graph.nodes[node_id]
    if best_snap.arc_m <= _SNAP_EPS_M:
        target = graph.nodes[best_edge.start_node]
        graph.add_edge(
            node_id,
            target.id,
            best_snap.distance_m,
            "outdoor",
            bidirectional=True,
            points=[[node.x, node.y], [target.x, target.y]],
        )
        return True
    if best_snap.total_m - best_snap.arc_m <= _SNAP_EPS_M:
        target = graph.nodes[best_edge.end_node]
        graph.add_edge(
            node_id,
            target.id,
            best_snap.distance_m,
            "outdoor",
            bidirectional=True,
            points=[[node.x, node.y], [target.x, target.y]],
        )
        return True

    snap_id = f"snap:{node_id}"
    graph.add_node(
        NavNode(id=snap_id, crs="wgs84", floor_id=None, x=best_snap.lng, y=best_snap.lat)
    )
    if best_edge.forward:
        graph.add_edge(
            best_edge.start_node,
            snap_id,
            best_snap.arc_m,
            "outdoor",
            points=[list(point) for point in best_snap.from_start],
        )
        graph.add_edge(
            snap_id,
            best_edge.end_node,
            best_snap.total_m - best_snap.arc_m,
            "outdoor",
            points=[list(point) for point in best_snap.to_end],
        )
    if best_edge.backward:
        graph.add_edge(
            best_edge.end_node,
            snap_id,
            best_snap.total_m - best_snap.arc_m,
            "outdoor",
            points=[list(point) for point in reversed(best_snap.to_end)],
        )
        graph.add_edge(
            snap_id,
            best_edge.start_node,
            best_snap.arc_m,
            "outdoor",
            points=[list(point) for point in reversed(best_snap.from_start)],
        )
    graph.add_edge(
        node_id,
        snap_id,
        best_snap.distance_m,
        "outdoor",
        bidirectional=True,
        points=[[node.x, node.y], [best_snap.lng, best_snap.lat]],
    )
    return True
