import 'dart:typed_data';

/// 浏览器/平台选择到的文件（名称、MIME 与字节）。
class PickedFile {
  const PickedFile({
    required this.name,
    required this.mime,
    required this.bytes,
  });

  final String name;
  final String mime;
  final Uint8List bytes;
}

typedef PickImageFileFn = Future<PickedFile?> Function();
