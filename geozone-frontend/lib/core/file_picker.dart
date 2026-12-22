import 'picked_file.dart';
import 'file_picker_stub.dart'
    if (dart.library.js_interop) 'file_picker_web.dart'
    as impl;

export 'picked_file.dart';

/// 选择图片的默认实现；Widget 测试可替换为假实现。
PickImageFileFn pickImageFile = impl.pickImageFileImpl;
