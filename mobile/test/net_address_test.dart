import 'package:flutter_test/flutter_test.dart';
import 'package:basalt_mobile/src/net_address.dart';

void main() {
  final base = Uri.parse('http://100.110.144.5:7232');

  test('a file reference with the name after the id is the reference the app resolves', () {
    expect(fixAddresses('[Le_feu.pdf](tadamoo-file:35ac582e949d:Le_feu.pdf)', base), '[Le_feu.pdf](tadamoo-file:35ac582e949d)');
    expect(fixAddresses('[Le_feu.pdf](file:35ac582e949d:Le_feu.pdf)', base), '[Le_feu.pdf](tadamoo-file:35ac582e949d)');
    expect(fixAddresses('[a](tadamoo-file:35ac582e949d)', base), '[a](tadamoo-file:35ac582e949d)');
  });

  test('the file route at the address the app reaches the server at becomes the reference, with or without /file', () {
    expect(fixAddresses('[a](http://100.110.144.5:7232/api/outputs/c6496a7f/35ac582e949d)', base), '[a](tadamoo-file:35ac582e949d)');
    expect(fixAddresses('![a](http://100.110.144.5:7232/api/outputs/c6496a7f/35ac582e949d/file)', base), '![a](tadamoo-file:35ac582e949d)');
    expect(fixAddresses('[a](http://127.0.0.1:7232/api/outputs/c6496a7f/35ac582e949d)', base), '[a](tadamoo-file:35ac582e949d)');
  });

  test('a route that is not the file itself is left as it is', () {
    const convert = '[a](http://100.110.144.5:7232/api/outputs/c6496a7f/35ac582e949d/convert?format=docx)';
    expect(fixAddresses(convert, base), convert);
  });

  test('the file reference is normalised also for an app pointed at a loopback address', () {
    expect(fixAddresses('[a](tadamoo-file:35ac582e949d:a.pdf)', Uri.parse('http://127.0.0.1:7232')), '[a](tadamoo-file:35ac582e949d)');
  });
}
