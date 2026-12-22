"""楼层锚定变换：本地二维米制坐标 → WGS84（详细设计 3.3.3 / 4.4）。

anchor 支持两种形态：
1. 已固化仿射参数：{"a":..,"b":..,"c":..,"d":..,"e":..,"f":..}
   映射：lng = a*x + b*y + c；lat = d*x + e*y + f
2. 控制点对（≥2）：[{"local":{"x":..,"y":..},"global":{"lat":..,"lng":..}}, ...]
   - 2 个控制点：拟合相似变换（旋转+缩放+平移）
   - ≥3 个控制点：最小二乘拟合仿射变换
"""

from __future__ import annotations

from typing import Any

from shapely.affinity import affine_transform
from shapely.geometry.base import BaseGeometry

_AFFINE_KEYS = ("a", "b", "c", "d", "e", "f")


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"锚定参数 {name} 必须为数值")
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        raise ValueError(f"锚定参数 {name} 必须为有限数值")
    return result


def _affine_from_control_points(
    points: list[dict[str, Any]],
) -> tuple[float, float, float, float, float, float]:
    if len(points) < 2:
        raise ValueError("锚定控制点至少需要 2 个")
    local: list[tuple[float, float]] = []
    glob: list[tuple[float, float]] = []
    for index, item in enumerate(points):
        if not isinstance(item, dict):
            raise ValueError("锚定控制点格式错误")
        lv = item.get("local")
        gv = item.get("global")
        if not isinstance(lv, dict) or not isinstance(gv, dict):
            raise ValueError("锚定控制点格式错误")
        local.append(
            (
                _number(lv.get("x"), f"local.x[{index}]"),
                _number(lv.get("y"), f"local.y[{index}]"),
            )
        )
        glob.append(
            (
                _number(gv.get("lng"), f"global.lng[{index}]"),
                _number(gv.get("lat"), f"global.lat[{index}]"),
            )
        )

    if len(points) == 2:
        (x1, y1), (x2, y2) = local
        (gx1, gy1), (gx2, gy2) = glob
        dx, dy = x2 - x1, y2 - y1
        denom = dx * dx + dy * dy
        if denom < 1e-12:
            raise ValueError("锚定控制点 local 坐标不能重合")
        dgx, dgy = gx2 - gx1, gy2 - gy1
        k_re = (dgx * dx + dgy * dy) / denom
        k_im = (dgy * dx - dgx * dy) / denom
        a, b = k_re, -k_im
        c = gx1 - (a * x1 + b * y1)
        d, e = k_im, k_re
        f = gy1 - (d * x1 + e * y1)
        return a, b, c, d, e, f

    # ≥3 控制点：最小二乘拟合仿射（分别对 lng / lat 解 3 元正规方程）
    n = float(len(local))
    sx = sum(p[0] for p in local)
    sy = sum(p[1] for p in local)
    sxx = sum(p[0] * p[0] for p in local)
    sxy = sum(p[0] * p[1] for p in local)
    syy = sum(p[1] * p[1] for p in local)

    def solve(targets: list[float]) -> tuple[float, float, float]:
        st = sum(targets)
        sxt = sum(local[i][0] * targets[i] for i in range(len(targets)))
        syt = sum(local[i][1] * targets[i] for i in range(len(targets)))
        # 矩阵 M = [[sxx,sxy,sx],[sxy,syy,sy],[sx,sy,n]]，解 M·[a,b,c]ᵀ = [sxt,syt,st]ᵀ
        m = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]]
        rhs = [sxt, syt, st]

        def det3(mat: list[list[float]]) -> float:
            return (
                mat[0][0] * (mat[1][1] * mat[2][2] - mat[1][2] * mat[2][1])
                - mat[0][1] * (mat[1][0] * mat[2][2] - mat[1][2] * mat[2][0])
                + mat[0][2] * (mat[1][0] * mat[2][1] - mat[1][1] * mat[2][0])
            )

        determinant = det3(m)
        if abs(determinant) < 1e-12:
            raise ValueError("锚定控制点共线，无法拟合仿射变换")
        result: list[float] = []
        for col in range(3):
            replaced = [row[:] for row in m]
            for row in range(3):
                replaced[row][col] = rhs[row]
            result.append(det3(replaced) / determinant)
        return result[0], result[1], result[2]

    a, b, c = solve([p[0] for p in glob])
    d, e, f = solve([p[1] for p in glob])
    return a, b, c, d, e, f


def affine_params(anchor: Any) -> tuple[float, float, float, float, float, float]:
    """解析 anchor 为 6 个仿射参数 (a,b,c,d,e,f)；非法抛 ValueError。"""
    if isinstance(anchor, dict):
        values = []
        for key in _AFFINE_KEYS:
            if key not in anchor:
                raise ValueError(f"锚定缺少参数 {key}")
            values.append(_number(anchor[key], key))
        return values[0], values[1], values[2], values[3], values[4], values[5]
    if isinstance(anchor, list):
        return _affine_from_control_points(anchor)
    raise ValueError("不支持的楼层锚定格式")


def local_to_wgs84(anchor: Any, local_geom: BaseGeometry) -> BaseGeometry:
    """把楼层本地几何（米制）按锚定仿射变换为 WGS84 几何。"""
    a, b, c, d, e, f = affine_params(anchor)
    # shapely affine_transform 矩阵顺序：[a, b, d, e, xoff, yoff]
    return affine_transform(local_geom, [a, b, d, e, c, f])
