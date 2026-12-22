"""导航图算法单元测试：Dijkstra、折线投影/吸附、单向边与边元信息。"""

from __future__ import annotations

import pytest

from app.navigation.graph import (
    NavGraph,
    NavNode,
    OutdoorRoadEdge,
    attach_outdoor_point,
    euclid_m,
    haversine_m,
    polyline_length_m,
    snap_to_polyline,
)


def _add(graph: NavGraph, node_id: str, x: float, y: float, crs: str = "wgs84") -> None:
    graph.add_node(NavNode(id=node_id, crs=crs, floor_id=None, x=x, y=y))


def test_haversine_euclid_and_polyline_length():
    distance = haversine_m(121.0, 31.0, 121.0, 31.001)
    assert distance == pytest.approx(111.19, abs=0.2)
    assert euclid_m(0, 0, 3, 4) == 5.0
    points = [(121.0, 31.0), (121.0, 31.001), (121.001, 31.001)]
    expected = distance + haversine_m(121.0, 31.001, 121.001, 31.001)
    assert polyline_length_m(points) == pytest.approx(expected, rel=1e-6)


def test_shortest_path_and_direction():
    graph = NavGraph()
    for node_id in ("a", "b", "c", "d"):
        _add(graph, node_id, 0, 0)
    graph.add_edge("a", "b", 1.0, "outdoor")
    graph.add_edge("b", "d", 1.0, "outdoor")
    graph.add_edge("a", "c", 2.5, "outdoor")
    graph.add_edge("c", "d", 2.5, "outdoor")
    result = graph.shortest_path("a", "d")
    assert result is not None
    nodes, edges, distance = result
    assert nodes == ["a", "b", "d"]
    assert len(edges) == 2
    assert distance == pytest.approx(2.0)
    # 全部单向：反向不可达
    assert graph.shortest_path("d", "a") is None
    # 起点=终点
    same_nodes, same_edges, same_distance = graph.shortest_path("a", "a")  # type: ignore[misc]
    assert same_nodes == ["a"]
    assert same_edges == []
    assert same_distance == 0.0
    # 未知节点
    assert graph.shortest_path("a", "missing") is None


def test_bidirectional_reverse_meta_swapped():
    graph = NavGraph()
    _add(graph, "p", 0, 0, crs="local")
    _add(graph, "q", 0, 3, crs="local")
    graph.add_edge(
        "p",
        "q",
        3.0,
        "connector",
        bidirectional=True,
        connector_type="elevator",
        from_level=1,
        to_level=3,
        points=[[0, 0], [0, 3]],
    )
    result = graph.shortest_path("q", "p")
    assert result is not None
    _nodes, edges, distance = result
    assert distance == pytest.approx(3.0)
    edge = edges[0]
    assert edge.meta["from_level"] == 3
    assert edge.meta["to_level"] == 1
    assert edge.meta["points"] == [[0, 3], [0, 0]]


def test_snap_to_polyline_interior():
    line = [(121.0, 31.0), (121.001, 31.0)]
    snap = snap_to_polyline(line, 121.0005, 31.0001)
    assert snap.lng == pytest.approx(121.0005, abs=1e-6)
    assert snap.lat == pytest.approx(31.0, abs=1e-7)
    assert snap.distance_m == pytest.approx(11.12, abs=0.3)
    assert snap.arc_m == pytest.approx(snap.total_m * 0.5, rel=0.01)
    assert snap.from_start[0] == line[0]
    assert snap.from_start[-1][0] == pytest.approx(121.0005, abs=1e-6)
    assert snap.to_end[0][0] == pytest.approx(121.0005, abs=1e-6)
    assert snap.to_end[-1] == line[1]


def test_attach_outdoor_point_splits_oneway_edge():
    line = [(121.0, 31.0), (121.001, 31.0)]
    graph = NavGraph()
    _add(graph, "u", *line[0])
    _add(graph, "v", *line[1])
    _add(graph, "p", 121.0005, 31.0001)
    graph.add_edge("u", "v", polyline_length_m(line), "outdoor", points=[list(c) for c in line])
    edges = [OutdoorRoadEdge("u", "v", line, forward=True, backward=False)]
    assert attach_outdoor_point(graph, "p", 121.0005, 31.0001, edges, max_distance_m=50.0)

    # 终点可沿正向到达
    assert graph.shortest_path("p", "v") is not None
    # 单行道不可逆行
    assert graph.shortest_path("v", "p") is None
    # 从道路上游可中途退出到 p
    upstream = graph.shortest_path("u", "p")
    assert upstream is not None
    assert upstream[0][0] == "u" and upstream[0][-1] == "p"
    # 距道路超过阈值不吸附
    assert not attach_outdoor_point(
        graph, "p", 121.0005, 31.01, edges, max_distance_m=50.0
    )


def test_attach_outdoor_point_endpoint_and_twoway():
    line = [(121.0, 31.0), (121.001, 31.0)]
    graph = NavGraph()
    _add(graph, "u", *line[0])
    _add(graph, "v", *line[1])
    _add(graph, "p", 121.0, 31.00005)
    graph.add_edge(
        "u", "v", polyline_length_m(line), "outdoor", bidirectional=True, points=[list(c) for c in line]
    )
    edges = [OutdoorRoadEdge("u", "v", line, forward=True, backward=True)]
    assert attach_outdoor_point(graph, "p", 121.0, 31.00005, edges, max_distance_m=50.0)
    # 落在端点：与端点节点直连，双向道路两个方向都可达
    assert graph.shortest_path("p", "v") is not None
    assert graph.shortest_path("v", "p") is not None
