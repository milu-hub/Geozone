/// 轻量格式化工具（不引入 intl 依赖）。
String _two(int value) => value.toString().padLeft(2, '0');

String formatDateTime(DateTime? value) {
  if (value == null) {
    return '—';
  }
  final local = value.toLocal();
  return '${local.year}-${_two(local.month)}-${_two(local.day)} '
      '${_two(local.hour)}:${_two(local.minute)}';
}

String formatDistance(double meters) {
  if (meters >= 1000) {
    return '${(meters / 1000).toStringAsFixed(2)} km';
  }
  return '${meters.toStringAsFixed(1)} m';
}

String formatLatLng(double lat, double lng) {
  return '${lat.toStringAsFixed(6)}, ${lng.toStringAsFixed(6)}';
}

String shortId(String id) {
  return id.length <= 8 ? id : '${id.substring(0, 8)}…';
}
