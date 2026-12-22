import 'dart:convert';
import 'dart:typed_data';

/// 2×1 PNG（宽高比 2:1）：用于底图上传/校准的假实现与真实后端联调测试。
final Uint8List testFloorPlanPngBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAAD0lEQVR4nGO4kOBwIcEBAAs3AuFgdiZwAAAAAElFTkSuQmCC',
);
