import 'package:basalt_mobile/src/files.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

const _picker = MethodChannel('app.basalt/picker');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  tearDown(() => messenger.setMockMethodCallHandler(_picker, null));

  test('a saved file is opened through the phone: the address and the name go to it, and its answer is the answer', () async {
    MethodCall? seen;
    messenger.setMockMethodCallHandler(_picker, (call) async {
      seen = call;
      return true;
    });
    expect(await Pickers.open(Uri.parse('content://docs/doc/12'), 'report.pdf'), isTrue);
    expect(seen!.method, 'openFile');
    expect(seen!.arguments, {'uri': 'content://docs/doc/12', 'name': 'report.pdf'});
  });

  test('no app that takes the file, or a phone that refuses, is false and not an error', () async {
    messenger.setMockMethodCallHandler(_picker, (call) async => false);
    expect(await Pickers.open(Uri.parse('content://docs/doc/12'), 'x.bin'), isFalse);
    messenger.setMockMethodCallHandler(_picker, (call) async => throw PlatformException(code: 'no'));
    expect(await Pickers.open(Uri.parse('content://docs/doc/12'), 'x.bin'), isFalse);
  });
}
