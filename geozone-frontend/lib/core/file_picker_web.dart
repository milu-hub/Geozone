import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'picked_file.dart';

@JS('document')
external _Document get _document;

extension type _Document(JSObject _) implements JSObject {
  external _InputElement createElement(String tagName);
}

extension type _InputElement(JSObject _) implements JSObject {
  external set type(String value);
  external set accept(String value);
  external set onchange(JSFunction? handler);
  external void click();
  external _FileList? get files;
}

extension type _FileList(JSObject _) implements JSObject {
  external int get length;
  external _File item(int index);
}

extension type _File(JSObject _) implements JSObject {
  external String get name;
  external String get type;
  external JSPromise<JSArrayBuffer> arrayBuffer();
}

/// Web 端通过隐藏的 `<input type="file">` 选择底图图片，读取为字节。
Future<PickedFile?> pickImageFileImpl() {
  final completer = Completer<PickedFile?>();
  final input = _document.createElement('input');
  input.type = 'file';
  input.accept = 'image/jpeg,image/png,image/webp';
  input.onchange = ((JSAny? _) {
    final files = input.files;
    if (files == null || files.length == 0) {
      if (!completer.isCompleted) {
        completer.complete(null);
      }
      return;
    }
    final file = files.item(0);
    file.arrayBuffer().toDart.then((buffer) {
      final Uint8List bytes = buffer.toDart.asUint8List();
      if (!completer.isCompleted) {
        completer.complete(
          PickedFile(name: file.name, mime: file.type, bytes: bytes),
        );
      }
    }).catchError((Object error) {
      if (!completer.isCompleted) {
        completer.completeError(error);
      }
    });
  }).toJS;
  input.click();
  return completer.future;
}
