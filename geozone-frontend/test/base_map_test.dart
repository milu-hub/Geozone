import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/models/indoor.dart';

double _round(double value) => (value * 1e6).roundToDouble() / 1e6;

void main() {
  test('BaseMapPlacement.fit 按图片比例适配楼层平面', () {
    final landscape = BaseMapPlacement.fit(
      planeWidthM: 40,
      planeHeightM: 30,
      imageWidthPx: 800,
      imageHeightPx: 600,
    );
    expect(landscape.widthM, 40);
    expect(landscape.heightM, 30);
    expect(landscape.centerX, 20);
    expect(landscape.centerY, 15);
    expect(landscape.rotationDeg, 0);

    final portrait = BaseMapPlacement.fit(
      planeWidthM: 40,
      planeHeightM: 30,
      imageWidthPx: 600,
      imageHeightPx: 800,
    );
    expect(portrait.widthM, 22.5);
    expect(portrait.heightM, 30);
    expect(portrait.centerX, 20);
    expect(portrait.centerY, 15);
  });

  test('BaseMapPlacement.fit 无平面尺寸时按 40m 宽默认居中', () {
    final placement = BaseMapPlacement.fit(
      imageWidthPx: 800,
      imageHeightPx: 600,
    );
    expect(placement.widthM, 40);
    expect(placement.heightM, 30);
    expect(placement.centerX, 20);
    expect(placement.centerY, 15);
  });

  test('BaseMapPlacement JSON 往返与旋转后四角', () {
    const placement = BaseMapPlacement(
      centerX: 10,
      centerY: 5,
      widthM: 8,
      heightM: 4,
      rotationDeg: 90,
    );
    final json = placement.toJson();
    expect(json, <String, dynamic>{
      'center_x_m': 10.0,
      'center_y_m': 5.0,
      'width_m': 8.0,
      'height_m': 4.0,
      'rotation_deg': 90.0,
    });
    final restored = BaseMapPlacement.fromJson(json);
    expect(restored.centerX, 10);
    expect(restored.centerY, 5);
    expect(restored.widthM, 8);
    expect(restored.heightM, 4);
    expect(restored.rotationDeg, 90);

    final corners = placement.corners();
    expect(corners.length, 4);
    final keys = corners
        .map((point) => '${_round(point.x)},${_round(point.y)}')
        .toSet();
    expect(keys, {'8.0,1.0', '8.0,9.0', '12.0,9.0', '12.0,1.0'});
  });
}
